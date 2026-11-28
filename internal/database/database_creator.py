import os
import sqlite3
from contextlib import closing

from config import DB_PATH

#SQL python learning reference for creating databases and tables: https://docs.python.org/3/library/sqlite3.html
def create_database():
    
    userTableSchema = '''userID int PRIMARY KEY,
                            firstName VARCHAR(24),
                            middleName VARCHAR(24),
                            lastName VARCHAR(24),
                            userName VARCHAR(24),
                            password char(256),
                            PIN char(256),
                            DOB DATE,
                            LBSAT DECIMAL(6,3),
                            HBSAT DECIMAL(6,3),
                            roleType varchar(9) NOT NULL,
                            IBAIR INT, 
                            IBOIR INT, 
                            BADL INT, 
                            BODL INT,
                            BAIDT TIME,
                            emergencyContactName VARCHAR(24),
                            emergencyContactPhone VARCHAR(24),
                            emergencyContactRelation VARCHAR(24)'''

    authenticationLogTableSchema = '''date DATE NOT NULL,
                                        time TIME NOT NULL,
                                        logNumber INT PRIMARY KEY,
                                        eventType CHAR(3) NOT NULL,
                                        userName VARCHAR(24),
                                        initiatingUserType VARCHAR(9) NOT NULL'''

    healthSafetyLogTableSchema = '''date DATE NOT NULL,
                                    time TIME NOT NULL,
                                    logNumber INT PRIMARY KEY,
                                    eventType VARCHAR(4) NOT NULL,
                                    amountInsulinDelivered INT,
                                    glucoseReading DECIMAL(6,3),
                                    safetyLimitChanged VARCHAR(5),
                                    newAlertThreshold DECIMAL(6,3),
                                    newInsulinAmount INT,
                                    userName VARCHAR(24),
                                    initiatingUserType VARCHAR(9)'''

    # making database owner only r/w
    previous_umask = os.umask(0o077)
    try:
        _create_tables(userTableSchema, authenticationLogTableSchema, healthSafetyLogTableSchema)
    finally:
        os.umask(previous_umask)
    
    try:
        os.chmod(DB_PATH, 0o600)
    # windows sometimes weird
    except OSError:
        pass


def _create_tables(userTableSchema, authenticationLogTableSchema, healthSafetyLogTableSchema):
    with closing(sqlite3.connect(DB_PATH)) as data_connection:
        with data_connection:
            data_connection.execute(f"CREATE TABLE IF NOT EXISTS Users({userTableSchema})")
            data_connection.execute(f"CREATE TABLE IF NOT EXISTS AuthenticationLog({authenticationLogTableSchema})")
            data_connection.execute(f"CREATE TABLE IF NOT EXISTS HealthSafetyLog({healthSafetyLogTableSchema})")

            data_connection.execute("""CREATE TABLE IF NOT EXISTS BasalSchedule (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                units REAL NOT NULL CHECK (units > 0),
                due TEXT NOT NULL)""")

            # log chain hash tble
            data_connection.execute("""CREATE TABLE IF NOT EXISTS LogChain (
                logTable TEXT NOT NULL,
                logNumber INT NOT NULL,
                chain TEXT NOT NULL,
                PRIMARY KEY (logTable, logNumber))""")

            # Logs are append-only
            for table in ("AuthenticationLog", "HealthSafetyLog", "LogChain"):
                for action in ("UPDATE", "DELETE"):
                    data_connection.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()}
                        BEFORE {action} ON {table}
                        BEGIN SELECT RAISE(ABORT, 'log rows cannot be changed or deleted'); END""")
