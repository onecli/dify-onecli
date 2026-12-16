# Privacy

This plugin connects a Dify app to OneCLI. This page says what the plugin handles and where it goes.

## What the plugin collects

Nothing. The plugin has no storage of its own, sends no usage data, and writes no request content to its logs.

## What the plugin handles

| Data | Where it goes |
| --- | --- |
| The agent session's token you enter | Stored by Dify as a secret credential. The plugin sends it to the OneCLI API and the OneCLI gateway, to prove which session is calling. It is never returned in a tool's answer. |
| The requests your app makes with **Call an API**: method, address, headers and body | Sent to the OneCLI gateway, which adds the credential from your vault and forwards the request to the API you named. |
| The answers of those APIs | Returned to your Dify app, which passes them to the model you chose. |
| The address you check with **Check a call** | Sent to the OneCLI API. Nothing is sent to the API you named. |

## Third parties

- **OneCLI.** Requests pass through the OneCLI gateway. OneCLI keeps a record of each call, which you can see in your OneCLI dashboard. OneCLI's privacy policy: https://onecli.sh/privacy
- **The APIs you call.** Each request goes to the API you named, under that API's own terms.
- **Your model provider.** Tool answers are passed to the model your Dify app uses, under that provider's terms.

When you run OneCLI yourself, requests pass through your own gateway and not through OneCLI Cloud.

## Your API keys

The plugin never receives your API keys. They stay in your OneCLI vault, and the gateway adds them to a request after it has left the plugin. An API that repeats request headers in its answer can send a key back in that answer. See the Security section of the README.

## Contact

support@onecli.sh
