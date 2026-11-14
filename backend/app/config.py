from pathlib import Path
from urllib.parse import urlparse

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


    database_url: SecretStr
    # MinIO object storage, as "host:port" or a URL ("https://..." turns TLS on)
    minio_endpoint: str
    # Address the *browser* uses for presigned upload URLs, when it differs from the one
    # the API uses (e.g. in Docker: API -> minio:9000, browser -> localhost:9000)
    minio_public_endpoint: str | None = None
    minio_access_key: SecretStr
    minio_secret_key: SecretStr
    # Fixed, so presigning never has to ask the server for the bucket region
    minio_region: str = "us-east-1"
    ingest_bucket: str
    vault_bucket: str
    server_secret_a: SecretStr
    jwt_secret: SecretStr
    frontend_origin: str
    # Unset in local dev: recipient codes are logged instead of emailed
    resend_api_key: SecretStr | None = None
    email_from: str = "CyberShield Transfer <onboarding@resend.dev>"

    # Content Provenance (C2PA) signing of delivered copies
    c2pa_key_path: str | None = None
    c2pa_cert_path: str | None = None
    c2pa_private_key_base64: SecretStr | None = None
    c2pa_cert_base64: str | None = None

    # Redis Keystore
    keystore_kek: SecretStr
    cache_url: str

    # RabbitMQ: the API publishes jobs, the background worker (app/worker.py) runs them
    rabbitmq_url: SecretStr
    # Jobs the worker runs at once. Each can hold a full-size image in memory (~1-3 GB
    # at the 60 MP cap, watermark.MAX_PIXELS), so size this to the worker's RAM.
    worker_concurrency: int = 4

    # Database connection pool settings (sized for 100+ concurrent requests)
    db_pool_size: int = 25
    db_max_overflow: int = 50
    db_pool_timeout: int = 30
    db_pool_recycle: int = 1800

    # OpenTelemetry tracing. If set (e.g. "http://jaeger:4318"), traces are exported via OTLP.
    otel_exporter_otlp_endpoint: str | None = None

    # Cloudflare Turnstile Bot Protection
    turnstile_secret_key: SecretStr | None = None
    turnstile_verify_url: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    dast_bypass_token: SecretStr | None = None
    # Reject tokens with no action. Off while pages loaded before actions were sent may
    # still be open; turn on (TURNSTILE_REQUIRE_ACTION=true) a deploy cycle later.
    turnstile_require_action: bool = False

    @field_validator("turnstile_secret_key", "dast_bypass_token")
    @classmethod
    def _blank_secret_is_unset(cls, value: SecretStr | None) -> SecretStr | None:
        # Compose passes a missing variable as "", which must mean "not configured"
        if value is None or not value.get_secret_value().strip():
            return None
        return SecretStr(value.get_secret_value().strip())

    @field_validator("turnstile_verify_url")
    @classmethod
    def _verify_url_https(cls, value: str) -> str:
        # Checked at startup, so a misconfigured URL can't surface as a 500 per request
        if not value.lower().startswith("https://"):
            raise ValueError("TURNSTILE_VERIFY_URL must use HTTPS")
        return value

    @property
    def redis_url(self) -> str:
        return self.cache_url

    @property
    def cookie_secure(self) -> bool:
        """Mark the session cookie Secure when the site is served over HTTPS."""
        return self.frontend_origin.lower().startswith("https://")

    @property
    def is_public_deployment(self) -> bool:
        """Served over HTTPS on a real host (prod, staged).

        Local dev and tests use plain HTTP or a local HTTPS host like https://localhost:8080.
        """
        return self.cookie_secure and urlparse(self.frontend_origin).hostname not in _LOCAL_HOSTS


settings = Settings()


