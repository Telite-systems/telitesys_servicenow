# Permissions

Generated from `telite/permissions.py`. Roles can be edited, and new ones added, in Settings.

**yes** means everywhere the role was given: the whole company or the named branches. **own** means only jobs assigned to that person. **company** marks permissions that work only when the role covers the whole company.

| Permission | Owner | Branch manager | Front desk | Technician | Sales | Stores | Accounts | Auditor |
|---|---|---|---|---|---|---|---|---|
| **Service** | | | | | | | | |
| See service jobs | yes | yes | yes | own |  | yes | yes | yes |
| Take in devices | yes | yes | yes |  |  |  |  |  |
| Edit job details and promised dates | yes | yes | yes |  |  |  |  |  |
| Assign technicians | yes | yes |  |  |  |  |  |  |
| Diagnose, log work, ask for parts, submit for QC | yes | yes |  | own |  |  |  |  |
| Record quality checks | yes | yes |  |  |  |  |  |  |
| Hand devices over to customers | yes | yes | yes |  |  |  |  |  |
| Send and accept devices between branches | yes | yes | yes |  |  |  |  |  |
| Prepare and send estimates | yes | yes | yes |  |  |  |  |  |
| Record the customer's decision | yes | yes | yes |  |  |  |  |  |
| Hand over with a balance due | yes | yes |  |  |  |  |  |  |
| **Customers** | | | | | | | | |
| See customers | yes | yes | yes | own | yes |  | yes | yes |
| See phone numbers and addresses | yes | yes | yes |  | yes |  | yes |  |
| Add and edit customers | yes | yes | yes |  | yes |  |  |  |
| Merge duplicate customers (company) | yes |  |  |  |  |  |  |  |
| **Money** | | | | | | | | |
| See internal costs and margin | yes | yes |  |  |  | yes | yes | yes |
| Record internal costs | yes | yes |  |  |  |  |  |  |
| See customer charges and balances | yes | yes | yes |  | yes |  | yes | yes |
| Adjust customer charges | yes | yes |  |  |  |  | yes |  |
| Give discounts | yes | yes |  |  |  |  | yes |  |
| Write off balances | yes |  |  |  |  |  |  |  |
| See collections | yes | yes | yes |  |  |  | yes | yes |
| Record collections | yes | yes | yes |  |  |  | yes |  |
| Refund and reverse collections | yes | yes |  |  |  |  | yes |  |
| Confirm and reconcile collections and invoices | yes | yes |  |  |  |  | yes |  |
| Open and close the daily cash register | yes | yes | yes |  |  |  | yes |  |
| Review cash variances | yes | yes |  |  |  |  | yes |  |
| Approve requests above limits | yes | yes |  |  |  |  |  |  |
| **Stock** | | | | | | | | |
| See stock | yes | yes | yes | yes | yes | yes |  | yes |
| Reserve, issue and take back parts | yes | yes |  |  |  | yes |  |  |
| Receive goods | yes | yes |  |  |  | yes |  |  |
| Adjust and count stock | yes | yes |  |  |  | yes |  |  |
| Transfer stock between branches | yes | yes |  |  |  | yes |  |  |
| Edit the item catalogue (company) | yes |  |  |  |  | yes |  |  |
| Purchase orders, suppliers and vendor returns | yes | yes |  |  |  | yes |  |  |
| **Sales** | | | | | | | | |
| See enquiries, quotes and orders | yes | yes | yes |  | yes | yes | yes | yes |
| Work enquiries, quotes and follow-ups | yes | yes | yes |  | yes |  |  |  |
| Reserve and dispatch orders | yes | yes |  |  | yes | yes |  |  |
| **Extras** | | | | | | | | |
| Maintenance contracts | yes | yes |  |  |  |  |  |  |
| Onsite and pickup visits | yes | yes | yes |  |  |  |  |  |
| **Company** | | | | | | | | |
| Operational reports | yes | yes |  |  |  |  | yes | yes |
| Financial reports | yes | yes |  |  |  |  | yes | yes |
| Export data | yes | yes |  |  |  |  | yes |  |
| Import data (company) | yes |  |  |  |  |  |  |  |
| See the audit log (company) | yes |  |  |  |  |  |  | yes |
| Invite and manage staff (company) | yes |  |  |  |  |  |  |  |
| Edit roles (company) | yes |  |  |  |  |  |  |  |
| Manage branches (company) | yes |  |  |  |  |  |  |  |
| Company settings (company) | yes |  |  |  |  |  |  |  |

## Hidden fields

- Phone numbers, email and addresses need *See phone numbers and addresses*. Technicians do not have it.
- Customer charges and balances, and internal costs and margin, are two separate permissions. A page leaves out what the person may not see. Exports, totals and printouts follow the same rules.
- Nobody can give another person more access than they hold themselves. The last owner cannot be removed.

## Limits and approvals

Every write-off, and refunds, discounts and stock corrections above the company's limit, need somebody with *Approve requests above limits*. With **separation of duties** switched on, that must be a different person from the one who asked. It starts switched off so that a three-person shop can work; it can only be switched on once two people can approve.

## Company presets

A preset fills in the starting setup. Everything can be changed later, and switching a part off keeps its records.

| | Small shop | Growing company | Multi-branch company |
|---|---|---|---|
| For | About 3 people and one branch. Compact menu, no approval chain. | 6 to 15 people, one or two branches, separate queues. | 15 to 30 people, branch managers, central stores and accounts. |
| Sales enquiries, quotes and orders | on | on | on |
| Stock, parts and purchasing | on | on | on |
| Daily cash register | off | on | on |
| Branch transfers | off | on | on |
| Warranty and rework | on | on | on |
| Maintenance contracts (AMC) | off | off | on |
| Onsite and pickup visits | off | on | on |
| Departments and queues | off | on | on |
| External invoice matching | on | on | on |
| Refund limit (₹) | 5000.00 | 2000.00 | 1000.00 |
| Discount limit (%) | 20 | 10 | 10 |
| Stock correction limit (₹) | 5000.00 | 2000.00 | 1000.00 |
| Departments | none | Sales, Service, Stores / Purchase, Accounts | Sales, Service, Stores / Purchase, Accounts |
