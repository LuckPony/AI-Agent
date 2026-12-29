from __future__ import annotations


def classify_llm_error(exc: Exception) -> str | None:
    """将常见上游模型服务异常（余额不足、鉴权失败、限流、超时）转换为亲民中文提示。"""
    status_code = getattr(exc, "status_code", None)
    text = f"{type(exc).__name__}: {exc}".lower()

    if (
        status_code == 402
        or "insufficient balance" in text
        or "insufficient_quota" in text
        or "quota exceeded" in text
        or "error code: 402" in text
    ):
        return "AI 模型账户余额不足，请联系管理员充值后重试（日程查看、电脑状态与提醒功能不受影响）。"

    if (
        status_code == 401
        or "invalid_api_key" in text
        or "incorrect api key" in text
        or "authenticationerror" in text
        or "error code: 401" in text
    ):
        return "AI 模型访问密钥无效或已过期，请联系管理员检查服务端配置。"

    if (
        status_code == 429
        or "ratelimiterror" in text
        or "rate limit" in text
        or "too many requests" in text
        or "error code: 429" in text
    ):
        return "AI 模型当前请求较频繁，请稍等几秒后再试。"

    if "timeout" in text or "timed out" in text:
        return "AI 模型响应超时，请稍后再试。"

    return None
