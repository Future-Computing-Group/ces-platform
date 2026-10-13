# Security Policy

CES is currently research software. Please report security issues privately through GitHub Security Advisories when available, or by contacting the repository maintainer directly before opening a public issue.

The CES backend has no application-level authentication. Bind it to loopback for local work, and require authentication at the ingress, reverse proxy, VPN, or cluster boundary for every shared deployment. CORS does not prevent direct API access.

Do not include SSH keys, cluster account details, scheduler project ids, private hostnames, database files, raw logs, or unpublished artifact URLs in issues or pull requests.

If a token or credential is committed by mistake, rotate it immediately. Removing the file in a later commit does not remove it from Git history, so public releases may also require history cleanup before the repository is shared broadly.
