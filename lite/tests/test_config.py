from __future__ import annotations

from lite import config as config_module
from lite.config import LiteConfig, with_visitor_credentials


def test_cloud_secrets_are_read_from_streamlit_secrets(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(config_module, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(config_module, "LITE_DIR", tmp_path)
    monkeypatch.setattr(config_module, "dotenv_values", lambda path: {})
    monkeypatch.setattr(config_module.os, "environ", {})
    monkeypatch.setattr(
        config_module,
        "_streamlit_secret_values",
        lambda: {
            "MODEL_NAME": "secret-model",
            "MODEL_API_KEY": "secret-model-key",
            "AMAP_MAPS_API_KEY": "secret-amap-key",
            "TAVILY_API_KEY": "secret-tavily-key",
            "APP_PASSWORD": "secret-password",
            "LITE_BYOK_ONLY": "true",
        },
    )

    config = config_module.load_config(env={})

    assert config.model_name == "secret-model"
    assert config.model_api_key == "secret-model-key"
    assert config.amap_api_key == "secret-amap-key"
    assert config.tavily_api_key == "secret-tavily-key"
    assert config.app_password == "secret-password"
    assert config.byok_only is True
    assert config.configured


def test_visitor_credentials_replace_owner_keys() -> None:
    owner = LiteConfig(
        model_name="owner-model",
        model_base_url="https://owner.example/v1",
        model_api_key="owner-model-key",
        amap_api_key="owner-amap-key",
        tavily_api_key="owner-tavily-key",
        app_password="owner-password",
        byok_only=True,
    )

    visitor = with_visitor_credentials(
        owner,
        model_name="visitor-model",
        model_base_url="https://visitor.example/v1/",
        model_api_key="visitor-model-key",
        amap_api_key="visitor-amap-key",
        tavily_api_key="visitor-tavily-key",
    )

    assert visitor.model_name == "visitor-model"
    assert visitor.model_base_url == "https://visitor.example/v1"
    assert visitor.model_api_key == "visitor-model-key"
    assert visitor.amap_api_key == "visitor-amap-key"
    assert visitor.tavily_api_key == "visitor-tavily-key"
    assert visitor.app_password == "owner-password"
    assert visitor.byok_only is True

    # The owner object is unchanged and visitor credentials never fall back to
    # the deployer's keys.
    assert owner.model_api_key == "owner-model-key"
    assert owner.amap_api_key == "owner-amap-key"
    assert owner.tavily_api_key == "owner-tavily-key"
