import os
import yaml
import logging

logger = logging.getLogger("app")

class ConfigLoader:
    def __init__(self, config_var="USER_CONFIG"):
        self.config_var = config_var

    def load_user_data(self):
        # read in config environment variable from GitHub secrets if exists
        config_string = os.environ.get(self.config_var)
        if not config_string:
            logger.error(f"Environment variable '{self.config_var}' is not set. Please set variable as a GitHub secret and try again.")
            raise ValueError(f"Missing environment variable '{self.config_var}'")
        logger.info("Loading config from GitHub secret...")
        try:
            config = yaml.safe_load(config_string)
        except yaml.YAMLError:
            # Parser exceptions include lines from USER_CONFIG, which is a secret.
            raise ValueError("USER_CONFIG contains invalid YAML; check its formatting") from None

        if config is None:
            raise ValueError("USER_CONFIG appears to be empty or invalid YAML")
        if not isinstance(config, dict):
            raise ValueError("USER_CONFIG must be a YAML mapping/dictionary")

        config.update(self.load_overrides())
        return config

    @staticmethod
    def load_overrides(var="CONFIG_OVERRIDES"):
        # Non-secret search filters (e.g. "min_floor: 2") from a repository variable, so a
        # filter can change without rewriting USER_CONFIG, which GitHub never shows again.
        raw = os.environ.get(var, "")
        if not raw.strip():
            return {}
        try:
            overrides = yaml.safe_load(raw)
        except yaml.YAMLError as error:
            raise ValueError(f"{var} contains invalid YAML: {error}") from None
        if not isinstance(overrides, dict):
            raise ValueError(f"{var} must be a YAML mapping, e.g. 'min_floor: 2'")
        protected = {"email", "first_name", "last_name", "net_income"}.intersection(overrides)
        if protected:
            raise ValueError(f"{var} must not contain personal fields: {', '.join(sorted(protected))}")
        logger.info("Applying %s: %s", var, ", ".join(sorted(overrides)))
        return overrides
