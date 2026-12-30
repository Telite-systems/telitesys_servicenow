# Decisions

| Decision | Why |
|---|---|
| One database for all companies, with row-level security, a query filter and checks in the code | One system to run and back up. A mistake in one layer does not expose data |
| The web login neither owns the tables nor can bypass security | Security rules apply to every query, also to mistakes |
| Company in the address (`/t/company/`) | Every browser tab stays in its company. No extra domains needed |
| Operators see counts only; support access needs the owner, is read-only, at most 24 hours | Customer data belongs to the company |
| Charges, costs, collections and stock movements are only added, never changed | Totals can always be explained |
| Refund and reversal are different things; a refund itself cannot be refunded | One means cash went out, the other means the entry was wrong |
| Unconfirmed UPI and bank payments count as collected, shown apart | The desk needs the balance to be right at once |
| Charges count for the intake branch, collections for the branch that took the money | Matches who sold and who holds the cash |
| Moving weighted average cost; serial units keep their own | Simple to explain, exact for expensive units |
| Separation of duties is a setting, off at first | A three-person shop could not work with it |
| Old data is imported into a new company, instead of changing the old tables in place | The old system stays usable as the way back |
| Old password hashes are not taken over | They were in a public repository |
| Amounts received in the past become one opening entry | The details were never recorded, so none are made up |
| WhatsApp and SMS are only simulated; email needs explicit settings | No customer gets a message by accident |
| No Redis or queue server; the worker uses PostgreSQL | Fewer parts at this size |
| Server-rendered pages with little JavaScript | Fast on phones, works with weak connections |
| Branch `claude/project-thread-iiwh3a` instead of `feat/saas-dry-run` | The workspace allows pushes only to this branch |
| The old application files were removed on this branch | There were three versions of one app. They stay in the Git history |
| No licence was added | The owner has to choose it |
| The old deploy workflow was removed | It pushed to a server without tests, from a branch that does not exist |
