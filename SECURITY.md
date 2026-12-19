# Security policy

## Supported versions

Only the latest release of dhanvantari gets fixes.

## Reporting a vulnerability

Please **don't open a public issue**. Report it privately through
[GitHub's security advisories](https://github.com/Theyashsawarkar/dhanvantari/security/advisories/new),
with what an attacker could do and how to reproduce it. You'll get a reply
within a week; a fix and a release follow as soon as it's confirmed, with
credit to you unless you'd rather not.

dhanvantari runs as your user and reads the journal, `/proc` and the folders it
documents. It never runs a fix by itself: a fix's commands go to dvarapala's
approval window and run only if you approve them (root ones with your password).
