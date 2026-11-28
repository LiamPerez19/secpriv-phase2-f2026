from .engine import Engine
from .models import Actor, CommandInput, CommandResult

COMMAND_CONFIGURE = "configure"
COMMAND_RECORD_GLUCOSE = "record_glucose"
COMMAND_BOLUS = "bolus"
COMMAND_SCHEDULE_BASAL = "schedule_basal"
COMMAND_RUN_DUE = "run_due"
COMMAND_READ_GLUCOSE = "read_glucose"
COMMAND_READ_SETTINGS = "read_settings"
COMMAND_READ_SCHEDULE = "read_schedule"
COMMAND_READ_DELIVERIES = "read_deliveries"


def execute(
    engine: Engine,
    actor: Actor,
    command: str,
    input: CommandInput | None = None,
) -> CommandResult:
    values = input or CommandInput()
    result = CommandResult()


    if command == COMMAND_CONFIGURE:
        if values.settings is None:
            raise ValueError("settings required")
        engine.configure(actor, values.settings)
        
    elif command == COMMAND_RECORD_GLUCOSE:
        if values.at is None:
            raise ValueError("timestamp required")
        engine.record_glucose(actor, values.glucose, values.at)
        
        
    elif command == COMMAND_BOLUS:
        engine.bolus(actor, values.units)
        
        
    elif command == COMMAND_SCHEDULE_BASAL:
        if values.due is None:
            raise ValueError("due time required")
        engine.schedule_basal(actor, values.units, values.due)
        
        
    elif command == COMMAND_RUN_DUE:
        engine._run_due(actor, require_clinician=True)
        
        
    elif command == COMMAND_READ_GLUCOSE:
        result.glucose = engine.read_glucose(actor)
        
        
    elif command == COMMAND_READ_SETTINGS:
        result.settings = engine.read_settings(actor)
        
        
    elif command == COMMAND_READ_SCHEDULE:
        result.schedule = engine.read_schedule(actor)
        
        
    elif command == COMMAND_READ_DELIVERIES:
        result.deliveries = engine.read_deliveries(actor)
        
    else:
        raise ValueError(f"unknown command {command!r}")

    return result
