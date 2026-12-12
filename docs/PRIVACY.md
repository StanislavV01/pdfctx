# pdfctx Cloud privacy policy (draft)

> Draft for the owner to review before publishing. It describes what the code in this repository
> does. It is not legal advice; have it checked for the places you operate in (for example GDPR in
> the EU).

**Last updated:** *(date of publication)*

## What we store

- **Your account:** your email address, the workspace it owns, and when it was created.
- **Your documents:** the files you upload, and the index pdfctx builds from them (text, tables,
  section titles, page numbers and boxes). Each workspace has its own folder and its own index file.
- **Usage:** how many pages each workspace indexed per month, to apply plan limits.
- **Audit log:** which API key or agent called which tool, and which blocks it received. You can read
  it with `GET /v1/audit`.
- **Billing:** Stripe holds your payment details. We store only the Stripe customer and subscription ids.

## What we do not do

- We do not train models on your documents or share them with anyone.
- Indexing and search run on our servers without any third-party model. pdfctx Cloud does not send
  your documents' text to any model provider.
- We do not sell data or use it for advertising.

## Deleting

- Delete a document with `DELETE /v1/documents/{id}`: the file and its index entries are removed.
- To delete your account and every document in it, email *(contact address)*. We delete it within
  30 days, including backups.

## Where

Data is stored with our hosting provider *(Fly.io, region)*. Sign-in links are sent through
*(email provider)*.

## Contact

*(name, address, email)*
