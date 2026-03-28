from scheduler import (
    Scheduler,
    ScheduleGenerateBody,
    input_data_from_schedule_api,
)
from fastapi import FastAPI, HTTPException, status
from pydantic import ValidationError


app = FastAPI()

@app.get("/health")
def health():
    return {"message": "Success!"}


@app.post("/api/schedule/generate")
async def schedule_generate(body: ScheduleGenerateBody):
    def minutes_to_hhmm(total_minutes: int) -> str:
        hours = total_minutes // 60
        minutes = total_minutes % 60
        return f"{hours:02d}:{minutes:02d}"

    try:
        data = input_data_from_schedule_api(body)
    except (ValueError, ValidationError) as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": str(e)},
        ) from e

    scheduler = Scheduler()
    result = scheduler.schedule(data)

    print(f"success={result.success}, penalty={result.penalty}, message={result.message}")

    if result.success:
        results = {
            "patient_id": result.appointments[0].patient_ids[0],
            "slots": [],
        }

        for appt in result.appointments:
            start_hhmm = minutes_to_hhmm(appt.start_min)
            end_hhmm = minutes_to_hhmm(appt.end_min)

            results["slots"].append({
                "position": appt.position_id,
                "doctor_id": appt.doctor_id,
                "start": start_hhmm,
                "end": end_hhmm,
            })

            print(
                f"position={appt.position_id}, doctor={appt.doctor_id}, patients={appt.patient_ids}, "
                f"start={appt.start_min} ({start_hhmm}), "
                f"end={appt.end_min} ({end_hhmm}), rep={appt.repetition_index}"
            )
        return results

    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={
            "message": result.message,
        },
    )