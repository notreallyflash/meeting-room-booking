"""The booking engine. Bookings belong to rooms; without a room, the HQ room.

- rules.py     Pure checks of a requested time against the configured rules.
- schedule.py  Pure calculation of a day's operating window and free/booked intervals.
- service.py   Database operations: create, list, fetch and cancel bookings.
"""
