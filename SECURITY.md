# Security Policy

DDD Tachograph Reader verifies digital signatures and certificate chains in
tachograph files. A flaw that makes the reader accept altered or unsigned data,
misreport a verdict, or leak personal data from a file is a security issue.

## Supported versions

Only the latest release receives security fixes. Please check that the issue
still occurs with the [latest release](https://github.com/Syax89/DDDTachograph_Reader/releases/latest)
or with `master` before reporting.

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Report it privately through GitHub:

1. Open the repository's **Security** tab.
2. Choose **Report a vulnerability**
   ([direct link](https://github.com/Syax89/DDDTachograph_Reader/security/advisories/new)).
3. Describe the problem, the affected version, and the steps or a minimal file
   that reproduces it.

**Never attach a real `.ddd` download.** Real files contain driver names, card
numbers, plates and VINs. Use a synthetic or anonymised file, or describe the
byte structure that triggers the problem.

## What to expect

This is a volunteer-maintained project, so reports are handled on a
best-effort basis, as time allows. There is no guaranteed response time.

- The report is read and, when it is confirmed, a fix is planned for a
  future release.
- Credit for the report and the timing of any public disclosure are agreed
  with the reporter.

## Scope

In scope:

- Signature or certificate-chain verification that reports "verified" for data
  that is not signed or not anchored to a trusted root.
- Parsing that crashes, hangs or exhausts memory on a crafted file.
- Personal data written to logs, settings or exports where the user did not
  ask for it.

Out of scope:

- Certificate revocation beyond the built-in list: the reader works offline. It
  carries a copy of the certificates the JRC publishes as revoked (read on the
  date the file `certs/revoked_certificates.json` states, renewed at every
  release) and looks nothing up; a certificate revoked after that date is not
  known to it.
- Legal interpretation of the results: the reader performs a technical check;
  it does not constitute an official verification and is not type-approved
  control software.
