# Synthetic data

**Everything here is invented.** No real customer, patient, employee, company or brand. Phone numbers use the pattern `050-000-XXXX`.

Built by `scripts/generate_data.py` (seed 2026). Dates are relative to **2026-12-29**, so pass that date to anything that decides who is due. Do not edit the files by hand: change the script and regenerate.

| File | Rows | What it stands for |
|---|---|---|
| `customers.csv` | 150 | Comax customer export: exam date, prescription, consent |
| `purchases.csv` | varies | Comax purchase history |
| `lab_orders.csv` | 60 | The lab's daily status file (open orders) |
| `frames.csv` | 120 | Frame catalog |
| `inventory.csv` | 600 | Stock of each frame in five stores |
| `transfer_messages.csv` | 30 | WhatsApp group requests, with the expected parse |
| `calendar_slots.csv` | | Appointment calendar, next 14 days |
| `message_history.csv` | | Renewal messages already sent |
| `unsubscribes.csv` | | Unsubscribe list |
| `stores.csv` | 5 | Stores, ordered north to south |
| `edge_cases.csv` | 16 | Customers C001 to C016: one per rule boundary, with the expected result |

The admin's upload screen takes these nine together (or `lab_orders.csv` alone, the daily file), by these names: `stores`, `frames`, `inventory`, `customers`, `purchases`, `lab_orders`, `calendar_slots`, `message_history`, `unsubscribes` (all `.csv`, UTF-8). `edge_cases.csv` and `transfer_messages.csv` are for tests and are not uploaded.

Assumptions: the column layouts are our own (the real export formats are unknown), and the chain's 14 stores are represented by five.

The prescription columns are medical information in a real system. They must never be sent to a model.
