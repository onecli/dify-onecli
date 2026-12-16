# OneCLI for Dify

Let a Dify agent or workflow call your APIs without holding their keys.

The keys stay in your [OneCLI](https://onecli.sh) vault. The plugin holds one thing, the token of an agent session. Each call goes through the OneCLI gateway, which adds the right key on the way out. You choose which services the session may use and when it ends, and you can pause or end it at any time.

- Source: https://github.com/onecli/dify-onecli
- Contact: support@onecli.sh

## What you need

- A OneCLI account, on [OneCLI Cloud](https://onecli.sh) or a OneCLI you run yourself.
- A vault with at least one API key service. This version is tested with API key services. LLM key services are not supported yet.
- An agent session for that vault.

## Set up

1. In OneCLI, open the vault and start an agent session. Choose the services it may use and how long it runs.
2. Copy the session's token. It starts with `oc_agent_` and is shown once.
3. In Dify, open the **OneCLI** plugin (under **Integrations**, then **Tool Plugin**, on Dify Cloud) and choose **API Key Authorization Configuration**.
4. Paste the token into **Agent session token**.
5. Leave **OneCLI API address** empty for OneCLI Cloud. Set it only when you run OneCLI yourself, for example `https://onecli.example.com`.

Dify checks the token with OneCLI when you save.

## Tools

| Tool | What it does |
| --- | --- |
| **Call an API** | Sends one HTTPS request to an API. The gateway adds the key from your vault. |
| **List services** | Shows the services the session may use, the hosts each serves, and whether each is working. Never a key. |
| **Check a call** | Asks OneCLI what it would decide for one call, without sending it. |

### Call an API

| Parameter | |
| --- | --- |
| Method | `GET`, `POST`, `PUT`, `PATCH`, `DELETE` or `HEAD` |
| Address | The full address, starting with `https://` |
| Headers | Optional. A JSON object, for example `{"Content-Type": "application/json"}` |
| Body | Optional. The request body as text |
| Service | Optional. The id of one service, when more than one serves the host |

It returns the status and the response body. The body is cut after 100,000 bytes.

Leave the credential out. `Authorization`, `Proxy-Authorization`, `Cookie` and `Host` headers are refused, because the gateway adds the credential itself.

## What the session can reach

A call works only for a host that one of the session's services serves. Any other host is refused by the gateway, with a link where a person can add the service. So the vault, not the prompt, decides where an agent's calls can go.

When a call is refused, the tool says why. A refusal by the gateway comes back as the tool's answer, so an agent can read it and react. A session that has ended or is paused fails the step, in a workflow too.

| The tool says | What to do |
| --- | --- |
| `no_service` | The vault has nothing for this host. A person adds the service in OneCLI. |
| `not_in_session` | The vault has the service, and the session was not given it. A person adds it on the session's page. |
| The session is paused | What started the session, for example a machine, was paused or taken off the vault. Restore that in OneCLI. The same token works again. |
| The session has ended or run out | Start a new session and paste its token in Dify. |

## Security

Read this before you connect a vault.

- **The agent can use every service the session was given.** Give a session only the services the app needs, and a short end date.
- **Dify shares the session with the whole workspace by default.** Change **Who can use** when you save the token if that is too wide.
- **Whoever can edit the Dify workspace can use the session.** The token is stored by Dify as a secret credential. It is not a key, and it stops working when the session ends or runs out, and while it is paused.
- **An API can send a key back.** A few APIs repeat the request's headers in their answer. Such an answer reaches the model with the key in it. The plugin removes OneCLI tokens from answers. It cannot recognise your API keys.
- **Answers go to your model provider.** What an API returns is passed to the model your Dify app uses.
- **Requests are limited.** HTTPS only, a 30 second timeout, a request body of 1 MB at most, and redirects are not followed.

## Connections

The plugin connects to two places and nowhere else:

- The OneCLI API (`https://api.onecli.sh`, or the address you set), to check the session and list its services.
- The OneCLI gateway of that session, which forwards each call to the API you named.

## Privacy

See [PRIVACY.md](PRIVACY.md).

## License

MIT. See [LICENSE](LICENSE).
