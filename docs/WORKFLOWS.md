# Workflows

## Service job

| From | To |
|---|---|
| Received | Diagnosis, Return unrepaired |
| Diagnosis | Awaiting approval, In repair, Return unrepaired, or a pause |
| Awaiting approval | Diagnosis, In repair, Waiting for customer, Return unrepaired |
| In repair | Quality check, Awaiting approval, Diagnosis, Return unrepaired, or a pause |
| Quality check | Ready for pickup, or back to In repair |
| Return unrepaired | Ready for pickup, Diagnosis |
| Ready for pickup | Delivered, In repair |
| Delivered | nothing: a comeback is a new, linked job |

The pauses are waiting for parts, waiting for customer, and with an outside workshop. Each needs a reason and a follow-up date, and goes back to where the work can continue. Anything not in the table is refused and changes nothing.

Three things stay separate: the **state of the repair**, the **money**, and **where the device is**.

**Intake** saves customer, device, condition, accessories, promised date, deposit and job number in one step.

**Estimate.** Each change is a new version. The customer's decision names the exact version and amount, who decided and how. Phone, WhatsApp and email decisions need a note as evidence. A customer can also decide through a private link that expires. Approval sets the customer charge. Later extra charges beyond the allowed tolerance need a new estimate.

**Starting the repair** needs an approved estimate, warranty cover, or a no-charge reason from somebody who may prepare estimates.

**Quality check.** A failed check item cannot be passed, and a failure goes back to repair with a note.

**Handover** needs the receiver's name, the customer's confirmation, and an explanation for missing accessories. With a balance due it is refused, unless the company allows credit and the person has that permission. Handover never records money, and recording money never hands over.

**Between branches.** A device is requested, sent and accepted. While travelling it belongs to no branch and cannot be handed over.

## Stock

- Every change is a movement. The balance per item and branch has on hand, reserved, damaged and in transit. `flask check-ledger` compares balances with movements.
- **Serial items** have one place and one status each: in stock, reserved, used, sold, damaged, in transit, with supplier, lost. A known serial cannot be received twice.
- **Parts for a job** are requested, reserved, issued, returned or cancelled. The cost is copied when issued. Unused parts return to stock, faulty ones to damaged stock.
- **Transfers** between branches may be received in part, with damaged pieces recorded apart. The rest stays in transit.
- **Stock counts** are refused if stock moved after counting started.
- Customers' devices are never stock.

## Purchasing

Order (draft, placed, partly received, received, cancelled), goods receipt with or without an order, and returns to the supplier with repair, replacement or credit as the outcome. Stock is valued at moving weighted average cost. Serial units keep their own cost.

## Sales

An enquiry moves from New through Contacted, Quoted and Negotiation to Won or Lost. A lost one can be reopened. It always has a next follow-up date. Quotes have versions, and accepting one creates the order once. Order lines are reserved, dispatched and possibly returned. The balance rule at dispatch is the same as for repairs. Returned goods do not refund money by themselves.

## Money

- **Charge**: what the customer owes. **Cost**: what the job cost the company. **Collection**: money received. They are never mixed.
- One collection can be split over several jobs and orders. The rest is customer credit.
- A **refund** gives money back. A **reversal** corrects an entry that should not exist. A **move** shifts money to another job. The original always stays.
- Refunds together can never pass the amount received, also when two people click at once.
- UPI and bank payments count as collected at once, and appear separately until somebody confirms them.
- With the **cash register** on, cash needs an open day. Closing compares counted and expected cash, and a difference is reviewed.
- **Tax invoices stay in your billing app.** Here you note their number and amount, and see where they differ from the job.
