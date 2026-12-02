"""历史广告管理、类型字典与费用查询。"""
from __future__ import annotations

from datetime import date

from loguru import logger
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.advertisement_db import retry_ad_read
from app.services.advertisement_orders import payment_locked_ids, unsettled_payment_ids
from common.models.advertisement import Advertisement, AdStatus, AdType
from common.models.data_dictionary import XYDataDictionary
from common.models.system_setting import SystemSetting
from common.schemas.common import ApiResponse
from common.services.advertisement_types import AD_TYPE_DICTIONARY
from common.utils.pagination import execute_paginated_with_filters
from common.utils.text_utils import escape_xss
from common.utils.time_utils import safe_isoformat
from common.db.query_conditions import not_deleted


class AdvertisementService:
    """广告服务，接收请求会话，不创建数据库连接池。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _prepare_content(title: str, content: str | None, link: str | None, image_url: str | None) -> tuple[str, str | None]:
        """在写库前统一校验转义后的标题、正文及地址长度，避免数据库截断或报错。"""
        if not title.strip():
            raise ValueError("广告标题不能为空")
        safe_title, safe_content = escape_xss(title.strip()), escape_xss(content)
        if len(safe_title) > 200:
            raise ValueError("广告标题过长，转义后不能超过200个字符，请缩短标题或减少特殊字符")
        if safe_content and len(safe_content.encode("utf-8")) > 65535:
            raise ValueError("广告正文过长，请缩短内容")
        if any(value and len(value) > 500 for value in (link, image_url)):
            raise ValueError("广告链接和图片地址不能超过500个字符")
        return safe_title, safe_content

    @retry_ad_read
    async def get_types(self) -> ApiResponse:
        """从数据字典读取四类广告的中文名称及费用键。"""
        rows = (await self.session.execute(select(XYDataDictionary).where(
            XYDataDictionary.dict_type == AD_TYPE_DICTIONARY,
            XYDataDictionary.enabled == 1,
            XYDataDictionary.dict_value.in_([item.value for item in AdType]),
        ).order_by(XYDataDictionary.sort_order))).scalars().all()
        if len(rows) != len(AdType):
            return ApiResponse(success=False, code=40001, message="广告类型字典未初始化完整，请联系管理员")
        return ApiResponse(success=True, data=[{
            "value": row.dict_value, "label": row.dict_label, "price_key": f"ad_price.{row.dict_value}",
        } for row in rows])

    async def _labels(self) -> dict[str, str]:
        """批量读取类型中文名称，避免列表逐行查询。"""
        result = await self.session.execute(select(XYDataDictionary.dict_value, XYDataDictionary.dict_label).where(
            XYDataDictionary.dict_type == AD_TYPE_DICTIONARY,
        ))
        return dict(result.all())

    @staticmethod
    def serialize(ad: Advertisement, labels: dict[str, str]) -> dict:
        """返回广告数据和字典中文名称，保持原有接口字段兼容。"""
        return {
            "id": ad.id, "user_id": ad.user_id, "title": ad.title, "content": ad.content,
            "link": ad.link, "expire_date": safe_isoformat(ad.expire_date), "image_url": ad.image_url,
            "ad_type": ad.ad_type.value, "ad_type_label": labels.get(ad.ad_type.value, ad.ad_type.value),
            "months": ad.months, "total_amount": ad.total_amount, "status": ad.status.value,
            "source": "local", "created_at": safe_isoformat(ad.created_at), "updated_at": safe_isoformat(ad.updated_at),
        }

    @retry_ad_read
    async def get_prices(self) -> ApiResponse:
        """一次查询四类单月费用；未配置返回空值，禁止用零价格掩盖缺失配置。"""
        keys = [f"ad_price.{item.value}" for item in AdType]
        result = await self.session.execute(select(SystemSetting.key, SystemSetting.value).where(SystemSetting.key.in_(keys)))
        values = dict(result.all())
        return ApiResponse(success=True, data={item.value: values.get(f"ad_price.{item.value}", "") or "" for item in AdType})

    @retry_ad_read
    async def list_ads(self, page: int, page_size: int, *, user_id: int | None = None, status: str | None = None, ad_type: str | None = None) -> ApiResponse:
        """按管理员筛选或申请用户隔离读取广告列表，使用后端分页。"""
        filters = [not_deleted(Advertisement)]
        if user_id is not None:
            filters.append(Advertisement.user_id == user_id)
        try:
            if status:
                filters.append(Advertisement.status == AdStatus(status))
            if ad_type:
                filters.append(Advertisement.ad_type == AdType(ad_type))
        except ValueError:
            return ApiResponse(success=False, code=40001, message="广告筛选类型或状态无效")
        ads, total = await execute_paginated_with_filters(self.session, Advertisement, filters=filters,
            order_by=[desc(Advertisement.created_at)], page=page, page_size=page_size)
        labels = await self._labels()
        items = [self.serialize(ad, labels) for ad in ads]
        if user_id is not None:
            for item in items:
                item["can_edit"] = False
        return ApiResponse(success=True, data={"items": items, "total": total, "page": page, "page_size": page_size})

    async def _get_ad(self, ad_id: int, user_id: int | None = None) -> Advertisement | None:
        """锁定待修改广告，普通用户必须匹配申请用户，软删除广告不可再操作。"""
        statement = select(Advertisement).where(Advertisement.id == ad_id, not_deleted(Advertisement))
        if user_id is not None:
            statement = statement.where(Advertisement.user_id == user_id)
        return (await self.session.execute(statement.with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()

    async def approve(self, ad_id: int, approved: bool) -> ApiResponse:
        """复核或取消复核广告，不修改类型及费用。"""
        ad = await self._get_ad(ad_id)
        if not ad:
            return ApiResponse(success=False, code=40001, message="广告不存在")
        if approved and ad.status != AdStatus.PENDING:
            message = "待付款广告不能复核，请先完成付款" if ad.status == AdStatus.UNPAID else "该广告当前不是待复核状态"
            return ApiResponse(success=False, code=40001, message=message)
        if not approved and ad.status != AdStatus.APPROVED:
            message = "待付款广告不能取消复核，请先完成付款" if ad.status == AdStatus.UNPAID else "该广告当前不是已复核状态"
            return ApiResponse(success=False, code=40001, message=message)
        ad.status = AdStatus.APPROVED if approved else AdStatus.PENDING
        await self.session.commit()
        return ApiResponse(success=True, message="复核成功" if approved else "已取消复核")

    async def delete(self, ad_id: int, user_id: int | None = None) -> ApiResponse:
        """软删除广告；存在尚未结算的付款订单时拒绝，避免付款后广告无法生效。"""
        ad = await self._get_ad(ad_id, user_id)
        if not ad:
            return ApiResponse(success=False, code=40001, message="广告不存在或无权删除")
        if await unsettled_payment_ids(self.session, [ad.id], lock=True):
            return ApiResponse(success=False, code=40001, message="广告已有支付订单，不能删除；如已付款请等待支付结果，未付款请联系管理员处理")
        ad.is_deleted = True
        await self.session.commit()
        logger.info("广告软删除完成：ad_id={} user_id={}", ad_id, user_id)
        return ApiResponse(success=True, message="删除成功")

    async def update_admin(self, ad_id: int, title: str, ad_type: str, *, content: str | None = None, link: str | None = None,
        expire_date: str | None = None, image_url: str | None = None, status: str | None = None) -> ApiResponse:
        """管理员编辑广告，先完成所有校验再修改实体，避免失败留下部分修改。"""
        try:
            selected_type = AdType(ad_type)
            selected_status = AdStatus(status) if status else None
            selected_date = date.fromisoformat(expire_date) if expire_date else None
        except ValueError:
            return ApiResponse(success=False, code=40001, message="广告类型、状态或日期格式无效")
        try:
            safe_title, safe_content = self._prepare_content(title, content, link, image_url)
        except ValueError as exc:
            return ApiResponse(success=False, code=40001, message=str(exc))
        ad = await self._get_ad(ad_id)
        if not ad:
            return ApiResponse(success=False, code=40001, message="广告不存在")
        payment_locked = bool(await payment_locked_ids(self.session, [ad.id], lock=True))
        if payment_locked and (
            selected_type != ad.ad_type
            or selected_date != ad.expire_date
        ):
            return ApiResponse(success=False, code=40001, message="广告已有支付订单，不能修改广告类型或到期日期")
        if ad.status == AdStatus.UNPAID and selected_status not in (None, AdStatus.UNPAID):
            return ApiResponse(success=False, code=40001, message="待付款广告不能直接修改审核状态，请先完成付款")
        if ad.status != AdStatus.UNPAID and selected_status == AdStatus.UNPAID:
            return ApiResponse(success=False, code=40001, message="已进入审核流程的广告不能改回待付款")
        ad.title, ad.content = safe_title, safe_content
        ad.link, ad.image_url, ad.ad_type, ad.expire_date = link, image_url, selected_type, selected_date
        if selected_status:
            ad.status = selected_status
        await self.session.commit()
        return ApiResponse(success=True, message="修改成功")
