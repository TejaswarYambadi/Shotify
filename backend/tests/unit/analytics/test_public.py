import uuid
from datetime import datetime, timezone

from app.modules.analytics.public import ClickInput


def test_click_input_repr_hides_ip_user_agent_and_referer():
    c = ClickInput(
        link_id=uuid.uuid4(),
        version=2,
        ip="203.0.113.77",
        user_agent="UA-secret",
        referer="https://r.example/?token=s3cr3t",
        clicked_at=datetime.now(timezone.utc),
    )
    text = repr(c) + str(c)
    assert str(c.link_id) in text and "version=2" in text
    for secret in ("203.0.113.77", "UA-secret", "s3cr3t"):
        assert secret not in text
