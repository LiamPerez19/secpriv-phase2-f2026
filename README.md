# AID dosing simulator

## Install

Requirements: **Python 3.10 or newer** (developed on 3.12) with `pip` and `venv`. Check with
`python3 --version` (on Windows: `py --version`). No other software is needed. SQLite ships with Python.

1. Unzip the project and open a terminal in the project folder (the one containing `main.py`).

2. Create and activate a virtual environment:

   | System | Create | Activate |
   |---|---|---|
   | Linux / macOS | `python3 -m venv .venv` | `source .venv/bin/activate` |
   | Windows (PowerShell) | `py -m venv .venv` | `.venv\Scripts\Activate.ps1` |
   | Windows (cmd) | `py -m venv .venv` | `.venv\Scripts\activate.bat` |

3. Dependencies: there is nothing to install. The program uses only the Python standard library.
   (`requirements.txt` is kept, but lists no packages.)

4. (Optional) Check the install by running the tests:

   ```
   python -m unittest discover -s . -p "test_*.py" -t .
   ```

5. Start the program **from the project folder**:

   ```
   python main.py
   ```

On the first run the program creates its database (`Automated_Insulin_Delivery.db`) and two
owner-only files next to it (`.key` and `.seal`, used to detect tampering with the logs), then asks
you to create the first clinician account (password of at least 8 characters). Keep those three files together.

To start over from scratch, close the program and delete the `.db`, `.key` and `.seal` files.
