# Running a classroom demonstration

## Individual session

Start in the folder containing [app.py](../app.py) and follow the [quick start](../README.md#quick-start). If the launcher is unavailable, create a virtual environment with Python 3.12, activate it and run the following commands.

```bash
python -m pip install -r requirements.txt
python app.py
```

Use separate browser profiles for the two customers. Tabs in the same profile can share local storage. A separate browser profile also triggers a new device check. Use the latest R3 DEVICE code for that username within three minutes. Use the R3 ADMIN key only on the host. Restarting the process changes the default manager key.

## Phone as the host

Install Python and pip in Termux. Put the source folder under your Termux home directory so the virtual environment can create executables. For a ZIP downloaded to Android's Downloads folder, grant storage access when prompted. Use a fresh destination directory.

```bash
pkg install python python-pip
termux-setup-storage
mkdir -p ~/r3-demo
python -m zipfile -e ~/storage/downloads/R3-Bank-GitHub.zip ~/r3-demo
cd ~/r3-demo
bash live.sh
```

If the archive has a different name, list it with `ls ~/storage/downloads` and adjust the extraction command. Complete the first dependency installation before class. Some Android environments may need a local compiler for Python packages.

1. Enable a password-protected personal hotspot. Connect the second device to it. Keep Termux active.
2. On the phone open [127.0.0.1:8080](http://127.0.0.1:8080). On the second device use the hotspot gateway address shown in its network settings with port 8080, for example `http://192.168.43.1:8080`. The actual address varies by device.
3. Use the appropriate R3 LIVE code from the phone terminal for each profile. A successful join rotates that code. Both devices now use the same database. Management is available only on the host via loopback.
4. Stop the server with Ctrl+C. Live mode binds to all interfaces and uses plain HTTP. Use only a trusted private network with demo data.

## Local data

The default database is `instance/core.db`. A new database starts with a separate ₸100 billion demo reserve. A manager can transfer reserve funds to a customer's linked bank account. The customer can then top up their card. Card-to-card transfers leave the reserve unchanged.

Registration and transfer lookup accept `+7 (701) 555-12-34`, `77015551234` and `87015551234` as the same customer number. The app stores `+77015551234`. A second registration with that number returns HTTP 409. The demo checks the number format, without contacting a mobile operator.

On startup, legacy numbers are checked before normalization. An invalid number or a collision stops startup with the affected customer IDs. Back up the entire instance directory with the server stopped. Resolve conflicts in a copy, or move the original directory aside to start a fresh demonstration. Never commit the database, keys, terminal output or virtual environment.

## Maintaining the project

Run [the tests](../README.md#tests) after changes. Regenerate the class diagram from the repository root with `python docs/make_uml.py`. The interface uses plain JavaScript and CSS with no frontend build step. For optional formatting use Ruff for Python and Prettier for the standalone JavaScript and CSS files.
