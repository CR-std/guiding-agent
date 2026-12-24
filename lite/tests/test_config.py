from __future__ import annotations

from lite import config as config_module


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
        },
    )

    config = config_module.load_config(env={})

    assert config.model_name == "secret-model"
    assert config.model_api_key == "secret-model-key"
    assert config.amap_api_key == "secret-amap-key"
    assert config.tavily_api_key == "secret-tavily-key"
    assert config.app_password == "secret-password"
    assert config.configured
