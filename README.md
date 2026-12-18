# R³ Bank

**SFT6212 · Design Patterns · Topic 23 — Online Banking and Fraud Detection System**

R³ Bank is a local banking simulator built with Python, Flask, SQLAlchemy and SQLite. Follow a transfer from the customer's screen to the manager's review queue, then inspect the sequence of design patterns used to process it. The customer interface supports English, Russian and Kazakh.

![Customer dashboard with card balance, transfers and spending breakdown](docs/preview/desktop.png)

## Quick start

Use Python 3.12 with pip and virtual environment support. Open a terminal in the directory containing `app.py`. The launchers create `.venv` and install [pinned dependencies](requirements.txt) on first use. This step requires internet access.

**Windows PowerShell**

```powershell
.\Start.cmd
```

**Linux, macOS or Termux**

```bash
bash start.sh
```

Open [127.0.0.1:5000](http://127.0.0.1:5000). Select **EN** in the language menu, choose a demo profile and enter the six-digit **R3 DEVICE** code printed in the terminal for that user. Keep the terminal open until you finish. Press Ctrl+C to stop the server.

| Demo profile | Username | Initial card balance |
| --- | --- | ---: |
| Rasul | `rasul` | ₸1,600,000 |
| Radmir | `radmir` | ₸340,000 |
| Rollan | `rollan` | ₸120,000 |

The demo password is `DemoR3@123`. The transaction PIN is `1234`. The transfer dialog displays a separate one-time code. Use fictional data only. The local database persists between runs.

## Five-minute walkthrough

1. **Send money.** As Rasul, transfer ₸2,500 to `radmir` or `8 (700) 000-11-01`. Confirm with the PIN and the displayed code. Check the debit in History and the credit in a separate browser profile.
2. **Review activity.** Open Management with the **R3 ADMIN** key from the host terminal. Inspect alerts, change an account restriction and check the banner on that customer's dashboard. The manager sees the [risk assessment](SHIELD.md). The customer sees the outcome.
3. **Trace a transfer.** Open **Design Patterns** from Management. Choose the third scenario, an interbank transfer. The trace shows all twelve patterns. Compare it with the frozen-card scenario, which stops at the access check. Each run creates fresh demo records.
4. **Try a referral.** Copy Rasul's Friends code. Radmir must apply it before his first Club purchase. Buy the ₸20,000 rail ticket as Radmir. The 10% discount reduces the price to ₸18,000. At 6%, cashback is ₸1,080. Both participants also receive ₸500 once the invited user makes a qualifying purchase of at least ₸5,000 after discount. Monthly cashback is capped at ₸30,000 per customer.

| Club offers and referrals | Mobile dashboard |
| --- | --- |
| <img src="docs/preview/club.png" alt="Partner discounts, cashback and referral eligibility" width="690"> | <img src="docs/preview/phone.png" alt="Dark dashboard in a mobile viewport" width="200"> |

## Design patterns

[Class diagram](static/uml.svg) · [Interactive inspector](http://127.0.0.1:5000/patterns) · [Scenario tests](tests/test_patterns.py)

| Family | Implementation | Responsibility |
| --- | --- | --- |
| Creational | [Singleton](patterns/creational/singleton.py) | Share configuration, gateways and the event bus within one process. |
| Creational | [Builder](patterns/creational/builder.py) | Assemble a transfer draft with its destination, amount and fee. |
| Creational | [Factory Method](patterns/creational/factory_method.py) | Create the selected notification channel. |
| Structural | [Facade](patterns/structural/facade.py) | Coordinate validation, execution and reversals for HTTP handlers. |
| Structural | [Proxy](patterns/structural/proxy.py) | Check access, card status and PIN before protected operations. |
| Structural | [Adapter](patterns/structural/adapter.py) | Expose a common interface for two simulated external banks. |
| Structural | [Decorator](patterns/structural/decorator.py) | Add masking, security alerts and delivery logs to notifications. |
| Behavioral | [Strategy](patterns/behavioral/strategy.py) | Select the fee calculation for a route and transfer speed. |
| Behavioral | [Chain of Responsibility](patterns/behavioral/chain.py) | Apply limits and fraud rules in order. |
| Behavioral | [Command](patterns/behavioral/command.py) | Encapsulate financial operations and their reversal logic. |
| Behavioral | [State](patterns/behavioral/state.py) | Control transitions between transaction states. |
| Behavioral | [Observer](patterns/behavioral/observer.py) | Deliver events to independent [subscribers](patterns/behavioral/subscribers.py). |

[app.py](app.py) defines the HTTP routes and seeds the database. [models.py](models.py) holds the main tables. [money.py](money.py) converts amounts to integer tiyn for storage and arithmetic. [club.py](club.py) handles rewards and refunds. [phones.py](phones.py) normalizes customer numbers and checks existing records at startup.

## Tests

After the first launch, stop the server and run the command for your platform.

```powershell
.\.venv\Scripts\python.exe run_tests.py
```

```bash
.venv/bin/python run_tests.py
```

The [runner](run_tests.py) starts each test module in a separate process with an in-memory SQLite database. The suite covers 36 tests across 10 modules, including duplicate phone numbers, transfer reversals, account restrictions, purchasing limits and referral rewards. [GitHub Actions](.github/workflows/tests.yml) runs the suite on Ubuntu and Windows.

## Scope and credits

This is a classroom simulator. All balances, bank gateways, cards and notification deliveries are simulated. The app uses Flask's development server, local HTTP and visible demo codes. Keep it off the public internet. See the [demo guide](docs/DEMO.md) for phone hosting, local data and troubleshooting.

**Team** · Rasul Ashurov, Radmir Azatov and Rollan Agisaev

Adapted from [NovaWallet](https://github.com/PriyanshuChauhan-007/NovaWallet) by Priyanshu Chauhan. The original [MIT license](LICENSE) is included.

### Rebuilding the class diagram

The checked-in static/uml.svg works offline. To regenerate the six class views, install Graphviz (dot on PATH) and run `python docs/make_uml.py` from the project root. Graphviz is not required to run the bank.
