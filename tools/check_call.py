from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from onecli import OneCLIError

from onecli_gateway import METHODS, SetupError, explain, open_session, read_settings, redact, stop_if_session_stopped


class CheckCallTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        method = str(tool_parameters.get("method") or "GET").strip().upper()
        url = str(tool_parameters.get("url") or "").strip()
        if method not in METHODS:
            yield self.create_text_message("The method must be one of " + ", ".join(METHODS) + ".")
            return
        if not url.startswith("https://"):
            yield self.create_text_message("The address must start with https://.")
            return

        try:
            settings = read_settings(self.runtime.credentials)
            with open_session(settings) as me:
                verdict = me.check(method, url)
        except SetupError as error:
            yield self.create_text_message(str(error))
            return
        except OneCLIError as error:
            stop_if_session_stopped(error, settings)
            yield self.create_text_message(explain(error, settings))
            return

        code = getattr(verdict, "code", None)
        text = f"Decision: {verdict.decision}" + (f" ({code})" if code else "")
        if verdict.reason:
            text += "\n" + redact(verdict.reason, settings.token)
        yield self.create_text_message(text)
        yield self.create_variable_message("decision", str(verdict.decision))
