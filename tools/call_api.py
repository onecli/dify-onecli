from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from onecli_gateway import CallError, SetupError, parse_headers, read_settings, send


class CallApiTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        try:
            settings = read_settings(self.runtime.credentials)
            result = send(
                settings,
                str(tool_parameters.get("method") or "GET"),
                str(tool_parameters.get("url") or ""),
                headers=parse_headers(tool_parameters.get("headers")),
                body=str(tool_parameters.get("body") or "") or None,
                service_id=str(tool_parameters.get("service_id") or "") or None,
            )
        except (SetupError, CallError) as error:
            yield self.create_text_message(str(error))
            yield self.create_variable_message("sent", False)
            return

        lines = [f"Status: {result.status}"]
        if result.refusal:
            # The refusal already says what the gateway's body says. The body
            # itself is still in the `body` variable.
            lines.append(result.refusal)
        else:
            lines.append(result.body)
        if result.truncated:
            lines.append("[The answer was cut after 100,000 bytes.]")
        yield self.create_text_message("\n".join(lines))
        yield self.create_variable_message("sent", True)
        yield self.create_variable_message("status", result.status)
        yield self.create_variable_message("body", result.body)
