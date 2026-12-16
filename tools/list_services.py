from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from onecli import OneCLIError

from onecli_gateway import SetupError, explain, open_session, read_settings, stop_if_session_stopped

MOST = 200


class ListServicesTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        try:
            settings = read_settings(self.runtime.credentials)
            with open_session(settings) as me:
                status = me.status()
                services = []
                for service in me.iterate_services():
                    services.append(service)
                    if len(services) >= MOST:
                        break
        except SetupError as error:
            yield self.create_text_message(str(error))
            return
        except OneCLIError as error:
            stop_if_session_stopped(error, settings)
            yield self.create_text_message(explain(error, settings))
            return

        lines = [f'Agent session "{status.name}" on vault "{status.vault.name}", until {status.expires_at}.']
        if not services:
            lines.append("It was given no services. A person can add one on the session's page in OneCLI.")
        for service in services:
            line = (
                f"- {service.name} (id {service.id}): hosts {', '.join(service.hosts) or 'none'}; "
                f"allows {', '.join(service.allows) or 'nothing'}; {service.state}"
            )
            if service.needs_approval:
                line += "; some calls wait for a person's approval"
            lines.append(line)
        yield self.create_text_message("\n".join(lines))
        yield self.create_variable_message("service_count", len(services))
        yield self.create_variable_message("hosts", sorted({host for service in services for host in service.hosts}))
