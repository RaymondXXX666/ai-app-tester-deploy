from datetime import datetime
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel


app = FastAPI(title="QuickBook")

bookings = []


class BookingRequest(BaseModel):
    name: str
    email: str
    date: str
    guests: int
    special_requests: str = ""


@app.get("/", response_class=HTMLResponse)
async def home():
    return """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">

    <title>QuickBook</title>

    <style>
        body {
            font-family: Arial, sans-serif;
            background: #f5f5f5;
            margin: 0;
            padding: 40px;
        }

        .container {
            max-width: 620px;
            margin: auto;
            background: white;
            padding: 32px;
            border-radius: 12px;
            box-shadow: 0 4px 18px rgba(0, 0, 0, 0.08);
        }

        h1 {
            margin-top: 0;
        }

        .field {
            margin-bottom: 18px;
        }

        label {
            display: block;
            margin-bottom: 6px;
            font-weight: 600;
        }

        input,
        textarea {
            width: 100%;
            box-sizing: border-box;
            padding: 10px;
            border: 1px solid #bbb;
            border-radius: 6px;
        }

        button {
            padding: 12px 20px;
            border: 0;
            border-radius: 6px;
            cursor: pointer;
            font-size: 16px;
        }

        #status {
            margin-top: 18px;
        }

        .navigation {
            margin-top: 28px;
        }

        #recent-bookings {
            margin-top: 20px;
        }
    </style>
</head>

<body>

<div class="container">

    <h1>QuickBook</h1>

    <p>Book a table quickly and easily.</p>

    <form id="booking-form">

        <div class="field">
            <label for="name">Name</label>
            <input
                id="name"
                name="name"
                type="text"
            >
        </div>

        <div class="field">
            <label for="email">Email</label>
            <input
                id="email"
                name="email"
                type="text"
            >
        </div>

        <div class="field">
            <label for="date">Booking date</label>
            <input
                id="date"
                name="date"
                type="date"
            >
        </div>

        <div class="field">
            <label for="guests">Number of guests</label>
            <input
                id="guests"
                name="guests"
                type="number"
                value="1"
            >
        </div>

        <div class="field">
            <label for="special_requests">Special requests</label>
            <textarea
                id="special_requests"
                name="special_requests"
            ></textarea>
        </div>

        <button type="submit">
            Book table
        </button>

    </form>

    <p id="status" role="status"></p>

    <div id="recent-bookings">
        <h2>Recent bookings</h2>
        <ul id="booking-list"></ul>
    </div>

    <div class="navigation">
        <a href="bookings">View all bookings</a>
    </div>

</div>


<script>

const form = document.getElementById("booking-form");

form.addEventListener("submit", async (event) => {

    event.preventDefault();

    const formData = new FormData(form);

    const payload = {
        name: formData.get("name"),
        email: formData.get("email"),
        date: formData.get("date"),
        guests: Number(formData.get("guests")),
        special_requests: formData.get("special_requests")
    };

    const response = await fetch("api/bookings", {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify(payload)
    });

    const status = document.getElementById("status");

    if (!response.ok) {
        const data = await response.json();
        status.textContent = data.detail || "Something went wrong.";
        return;
    }

    const booking = await response.json();

    const list = document.getElementById("booking-list");

    const item = document.createElement("li");

    item.textContent =
        `${booking.name} — ${booking.date} — ${booking.guests} guest(s)`;

    list.appendChild(item);

    form.reset();

    document.getElementById("guests").value = "1";

    status.textContent = "";

});

</script>

</body>
</html>
"""


@app.post("/api/bookings")
async def create_booking(booking: BookingRequest):

    if booking.guests < 0:
        raise HTTPException(
            status_code=400,
            detail="Guest count cannot be negative."
        )

    record = {
        "id": str(uuid4()),
        "name": booking.name,
        "email": booking.email,
        "date": booking.date,
        "guests": booking.guests,
        "special_requests": booking.special_requests,
        "created_at": datetime.utcnow().isoformat()
    }

    bookings.append(record)
    # Keep the disposable demo bounded when hosted online.
    del bookings[:-200]

    return record


@app.get("/api/bookings")
async def get_bookings():
    return bookings
