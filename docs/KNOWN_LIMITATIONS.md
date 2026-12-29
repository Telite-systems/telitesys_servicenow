# Known limitations

This is a tested trial system. It is **not declared ready for real customers**.

## Blocked: waiting for the owner

- **Public staging address.** Needs a server, a domain, an SSH login and a budget. The same scripts were rehearsed against an SSH server on the build machine.
- **Exposed credentials.** The old secrets are in the Git history of a public repository. See [the baseline review](BASELINE_REVIEW.md).
- **Real old data.** The import has only seen made-up data.
- **Licence.** The old README and the repository disagree.

## Before real customers

- Daily backups on another machine have to be set up. No point-in-time recovery: up to one day can be lost.
- One server, no standby. Updates interrupt the service for some seconds.
- No alerts. Something has to watch `/health/ready`.
- An independent security test has not been done.
- Email was tested with a stand-in, not with a real mail provider. WhatsApp and SMS have no provider.
- Uploaded images are re-encoded, but there is no virus scan. PDFs are stored as they are and always offered as downloads.
- Records are kept without automatic deletion. A company's deletion request is carried out by hand. Exports stay until removed.
- `FIELD_ENCRYPTION_KEY` cannot be changed without resetting sign-in codes.
- Pillow 13.0.0 has a known weakness (CVE-2026-137940) without a fixed version. It is in a function this app does not use. The automated check makes an exception for this one number. Remove it when a fix appears.

## By design, for now

- No tax invoices, payment gateway or accounting. Invoice numbers are matched with your billing app.
- No online payment of the SaaS subscription. Operators set plans by hand.
- English only. Texts are not yet translated.
- No work without a connection. The page says so, and forms are not saved offline.
- Tested in Chromium at computer and phone size. Not tested in Safari or Firefox, on real phones or with a screen reader. Accessibility checks were automated.
- Speed was measured on one 4-processor machine that also ran the database and the test itself.
