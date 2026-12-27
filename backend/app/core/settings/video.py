"""Video visits on our own Jitsi (D134; #635 W1).

``VIDEO_DOMAIN`` is the public video host (for example ``meet.example.invalid``) and
``VIDEO_APP_ID`` the issuer Jitsi's token authentication expects. ``VIDEO_APP_SECRET`` signs the
join tokens; it comes from OpenBao KV (secret/shri-health/api) or the environment, never from a
file in the repository, and is a SecretStr so it never shows in a repr, a log line or an error.
``VIDEO_XMPP_DOMAIN`` is Jitsi's internal XMPP domain, which its token check expects as ``sub``.
Any of the first three unset: video visits aren't configured and their routes answer 503.
"""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings


class VideoFields(BaseSettings):
    video_domain: str | None = Field(default=None, max_length=253)
    video_app_id: str | None = Field(default=None, max_length=100)
    video_app_secret: SecretStr | None = None
    video_xmpp_domain: str = Field(default="meet.jitsi", max_length=253)
