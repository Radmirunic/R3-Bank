# R³ Shield

The simulator uses deterministic rules and synthetic records. The [facade](patterns/structural/facade.py) builds a risk context from the ledger. The [handler chain](patterns/behavioral/chain.py) examines it in order. The manager sees the score and reasons. The customer sees the payment outcome and any restrictions on their account.

## Transfer decisions

The daily limit includes fees and earlier spending. Exceeding it stops processing before scoring. The remaining handlers add points up to a maximum of 100.

| Signal | Points |
| --- | ---: |
| Total debit of at least ₸30,000 | 30 |
| Debit of at least ₸1,500,000 consuming at least 90% of the balance | 30 |
| At least three completed or blocked transfers in the previous ten minutes | 35 |
| First payment to this recipient | 15 |
| External bank transfer | 10 |
| Fourth or later transfer between midnight and 06:00 in Almaty | 20 |
| At least ₸100,000 and five times the median of the last 20 completed transfers, with at least five observations | 20 |
| Outflow of at least 90% of incoming transfers and top-ups totaling at least ₸1,500,000 in 30 minutes | 25 |
| Strongest local tag on either participant — gaming, report or deny list | 35, 60 or 100 |

Registered merchant purchases skip frequency, new recipient, nighttime, median and rapid outflow checks. Bill payments have separate PIN and limit checks. External recipients have no local customer profile.

| Score | Outcome |
| --- | --- |
| 0–29 | Continue with normal confirmation. |
| 30–59 | Allow settlement after confirmation and notify the manager. |
| 60–79 | Hold without debiting. A manager can approve or decline the case within 15 minutes. Approval allows a matching retry and does not move funds by itself. |
| 80–100 | Block the transfer without debiting. |

For example, a ₸35,000 transfer to a new customer scores 45 if no other signals apply. It generates an alert. A manager's approval never overrides the daily limit. The application checks the operation again on execution.

## Authentication and restrictions

Internal transfers require a PIN and a one-time code regardless of score. Interbank transfers require a PIN. Three incorrect PIN attempts pause protected operations for ten minutes. After the pause, enter the correct PIN in card details. Another incorrect attempt locks the account until a manager intervenes.

A card freeze, a single pending transfer and an account restriction are separate controls. Accounts marked blocked, under review or under arrest retain access to balances, history and incoming transfers. Outgoing operations are suspended.

## Background

The project draws on the [Halyk Bank 2024 sustainability report, page 35](https://halykbank.com/storage/179/Sustainability-report-2024.pdf#page=35) and [Kaspi transfer security guidance](https://guide.kaspi.kz/client/ru/transfers/security/q19827). The team chose the thresholds for classroom scenarios. They have no calibration against real customer data. All tags are local simulations, with no connection to banks, law enforcement or external watch lists.

See [review handling](shield.py), [wallet access checks](patterns/structural/proxy.py) and [regression tests](tests/test_shield.py).
