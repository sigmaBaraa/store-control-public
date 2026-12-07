from telegram.error import BadRequest


def is_valid_email(email: str) -> bool:
    email = (email or "").strip()
    if "@" not in email:
        return False
    local, _, domain = email.partition("@")
    if not local or not domain or "." not in domain or domain.startswith(".") or domain.endswith("."):
        return False
    return True


async def safe_edit(query, text, **kwargs):
    try:
        await query.edit_message_text(text, **kwargs)
    except BadRequest:
        try:
            await query.message.reply_text(text, **kwargs)
        except Exception:
            pass
