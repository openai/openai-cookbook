# Security policy

## Report a vulnerability

[Report a Cookbook vulnerability privately on GitHub](https://github.com/openai/openai-cookbook/security/advisories/new).
Keep security details out of public issues, discussions, and pull requests.

Include the file path, a commit or recipe URL, and steps to reproduce the issue.
Describe what you expected, what happened, and who could be affected. Use synthetic
data and remove credentials, personal information, and private logs.

For an [archived recipe](https://developers.openai.com/cookbook/archive), include
the link to its original source so maintainers can identify the affected version.

For issues with OpenAI products or services, follow
[OpenAI’s coordinated vulnerability disclosure policy](https://openai.com/policies/coordinated-vulnerability-disclosure-policy/).

## What to report

Report security problems in examples, notebooks, or repository workflows. For
example, a sample might expose an API key in a browser, let an untrusted document
trigger a privileged tool, or write outside its intended directory.

## Writing safe examples

- Treat user input, uploaded files, external responses, and model outputs as
  untrusted. Check authorization before a tool reads private data or takes action.
- Keep credentials out of client code, notebook outputs, and logs.
- Give workflows that process contributions only the permissions they need.
