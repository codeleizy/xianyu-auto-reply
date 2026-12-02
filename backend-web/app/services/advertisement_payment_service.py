"""历史广告付款的结算与状态查询。"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from dateutil.relativedelta import relativedelta
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.advertisement_orders import lock_order_advertisement, payment_expired
from app.services.payment_config_service import CHANNEL_ZZCODE
from common.models.advertisement import Advertisement, AdStatus
from common.models.fund_flow import FundFlow
from common.models.recharge_order import RechargeOrder
from common.models.user import User, UserRole
from common.models.user_setting import UserSetting
from common.schemas.common import ApiResponse
from common.utils.time_utils import get_beijing_now_naive
from common.db.query_conditions import not_deleted


class AdvertisementPaymentService:
    """接收请求或回调会话，广告支付不改变申请用户余额。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def settle(self, order: RechargeOrder, ad_id: int | None = None) -> bool:
        """结算已支付订单；调用方先锁广告再锁订单，随后锁管理员，成功后由调用方提交事务。"""
        if order.order_type != "ad" or order.status != "paid":
            raise ValueError("订单不是已支付的广告订单")
        target_id = order.ad_id if order.ad_id is not None else ad_id
        if target_id is None:
            # 历史未关联订单仍由原轮询入口提供广告ID，不猜测归属或改写历史广告。
            return False
        if ad_id is not None and order.ad_id is not None and order.ad_id != ad_id:
            raise ValueError("支付订单与广告不匹配")
        ad = (await self.session.execute(select(Advertisement).where(
            Advertisement.id == target_id, Advertisement.user_id == order.user_id,
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
        if not ad:
            raise ValueError("支付订单对应的广告不存在")
        if order.ad_settled_at:
            return True
        amount = Decimal(order.amount)
        configured_amount = Decimal(ad.total_amount or "0")
        if not amount.is_finite() or amount <= 0:
            raise ValueError("广告支付订单金额无效，请联系管理员")
        if order.channel != CHANNEL_ZZCODE and amount != configured_amount:
            raise ValueError("支付金额与当前广告费用不匹配，请联系管理员")
        # 仅历史未关联订单保留旧状态判定，避免再次增加旧版本已记账的收入。
        # 新订单以自身结算标记幂等，每笔真实付款必须记录收入，复核状态不能代替付款事实。
        if order.ad_id is None and ad.status != AdStatus.UNPAID:
            order.ad_id = ad.id
            order.ad_settled_at = get_beijing_now_naive()
            logger.info("广告已生效，跳过重复结算：ad_id={} order_no={}", ad.id, order.order_no)
            return True
        admin = (await self.session.execute(select(User).where(User.role == UserRole.ADMIN)
            .order_by(User.id).limit(1).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
        if not admin:
            raise ValueError("管理员账户不存在，广告付款结算失败")
        setting = (await self.session.execute(select(UserSetting).where(
            UserSetting.user_id == admin.id, UserSetting.key == "balance",
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
        before = Decimal(setting.value or "0") if setting else Decimal("0")
        if not before.is_finite():
            raise ValueError("管理员余额数据异常，广告付款结算失败，请联系管理员")
        after = before + amount
        if setting:
            setting.value = str(after)
        else:
            self.session.add(UserSetting(user_id=admin.id, key="balance", value=str(after), description="用户余额"))
        self.session.add(FundFlow(user_id=admin.id, type="income", amount=str(amount), balance_before=str(before),
            balance_after=str(after), order_id=order.id, description=f"广告申请收入（广告ID:{ad.id} 标题:{ad.title}）"))
        if not isinstance(ad.months, int) or not 1 <= ad.months <= 120:
            raise ValueError("广告购买月数异常，请联系管理员")
        if ad.status == AdStatus.UNPAID and not ad.is_deleted:
            ad.status = AdStatus.APPROVED
            ad.expire_date = get_beijing_now_naive().date() + relativedelta(months=ad.months)
        order.ad_id, order.ad_settled_at = ad.id, get_beijing_now_naive()
        logger.info("广告付款结算完成：ad_id={} type={} order_no={} amount={}", ad.id, ad.ad_type.value, order.order_no, amount)
        return True

    async def poll(self, ad_id: int, order_no: str, user_id: int) -> ApiResponse:
        """查询当前用户付款状态，已支付时复用统一结算；拒绝跨广告、充值订单及重复消费。"""
        try:
            await lock_order_advertisement(self.session, order_no, user_id=user_id, fallback_ad_id=ad_id)
            order = (await self.session.execute(select(RechargeOrder).where(
                RechargeOrder.order_no == order_no, RechargeOrder.user_id == user_id,
            ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
            if not order:
                return ApiResponse(success=False, code=40001, message="支付订单不存在或无权查询")
            if order.order_type != "ad" or (order.ad_id is not None and order.ad_id != ad_id):
                return ApiResponse(success=False, code=40001, message="支付订单与广告不匹配")
            ad = (await self.session.execute(select(Advertisement).where(
                Advertisement.id == ad_id, Advertisement.user_id == user_id,
                not_deleted(Advertisement),
            ))).scalar_one_or_none()
            if not ad:
                return ApiResponse(success=False, code=40001, message="广告不存在")
            if order.status != "paid":
                if order.status in ("expired", "failed") or payment_expired(order):
                    return ApiResponse(success=False, code=40001, message="支付订单已失效，如已付款请联系管理员")
                if order.status != "pending":
                    return ApiResponse(success=False, code=40001, message="支付订单状态异常，请联系管理员")
                return ApiResponse(success=True, data={"status": "pending", "amount": order.amount})
            await self.settle(order, ad_id)
            await self.session.commit()
            return ApiResponse(success=True, data={"status": ad.status.value, "paid": True, "amount": order.amount})
        except (ValueError, InvalidOperation) as exc:
            await self.session.rollback()
            logger.opt(exception=exc).error("广告付款查询失败：ad_id={} order_no={} user_id={}", ad_id, order_no, user_id)
            return ApiResponse(success=False, code=40001, message=str(exc))

    async def notify(self, order: RechargeOrder, notify_data: dict, *, source: str = "支付宝异步通知",
        amount_key: str = "total_amount", verify_amount: bool = True) -> None:
        """校验实际支付金额并提交广告结算；失败由回调入口回滚并通知上游重试。

        Args:
            order: 已锁定的广告支付订单。
            notify_data: 已验签的支付渠道回调数据。
            source: 回调来源说明，用于异常日志及错误信息。
            amount_key: 回调数据中的实付金额字段名。
            verify_amount: 是否要求实付金额严格等于订单金额，支付宝使用此模式。
        Returns:
            无返回值；结算成功后提交订单、管理员余额和资金流水。
        """
        if verify_amount:
            paid_amount = Decimal(str(notify_data.get(amount_key, '')))
            if not paid_amount.is_finite() or paid_amount != Decimal(order.amount):
                raise ValueError(f'{source}金额与广告订单金额不一致')
        trade_no = str(notify_data.get('trade_no') or '')
        if not trade_no:
            raise ValueError(f'{source}缺少上游交易号')
        if order.trade_no and order.trade_no != trade_no:
            raise ValueError(f'{source}交易号与已支付广告订单不一致')
        if not order.trade_no:
            order.trade_no = trade_no
        if order.status != 'paid':
            order.status = 'paid'
            order.paid_at = get_beijing_now_naive()
        await self.settle(order)
        await self.session.commit()
