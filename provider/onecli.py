from typing import Any

from dify_plugin import ToolProvider
from dify_plugin.errors.tool import ToolProviderCredentialValidationError
from onecli import OneCLIError

from onecli_gateway import SetupError, explain, open_session, read_settings


class OnecliProvider(ToolProvider):
    def _validate_credentials(self, credentials: dict[str, Any]) -> None:
        """Ask OneCLI once whether the session's token works."""
        try:
            settings = read_settings(credentials)
            with open_session(settings) as me:
                me.status()
        except SetupError as error:
            raise ToolProviderCredentialValidationError(str(error)) from None
        except OneCLIError as error:
            raise ToolProviderCredentialValidationError(explain(error, settings)) from None
