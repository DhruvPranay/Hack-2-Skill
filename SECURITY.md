# Security

Found a problem? Open a
[private report](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository, or open an issue that doesn't give the details.

## What the app protects against

| Risk | Protection |
|---|---|
| One visitor changing another's simulation | Each browser has its own room, named by a random 96-bit ID |
| The room ID leaking | It is sent in a header or message, never in a web address |
| Another site using a visitor's session | No cookies; a custom header on every change; live updates only for our own page |
| Injected scripts | Strict Content-Security-Policy with no inline code; no HTML built from text |
| Being shown inside another site | `frame-ancestors 'none'` |
| Bad input | Every field is checked for type, length and range; errors never repeat what was sent |
| Overloading the server | Limits on visitors, tabs, request size, request rate, floods and open messages |
| Running up the Claude bill | A daily limit on messages read. Set a spending limit on the key as well |
| SOS text that tries to instruct Claude | Claude only fills in a fixed form; large or unclear requests wait for a person |
| Leaked keys | The key is read from the environment, and key files are ignored by Git |
| Vulnerable packages | Exact versions, scanned on every push |

## What it doesn't do

There are no accounts. Anyone with the link can run their own simulation. It holds no
real personal data, and SOS messages are forgotten when the room closes. If Claude is
switched on, the message text is sent to Anthropic's API to be read.
