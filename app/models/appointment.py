from app.extensions import db
from app.models.mixins import TimestampMixin


class Appointment(TimestampMixin, db.Model):
    __tablename__ = "appointments"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", name="fk_appointments_order_id_orders"),
        nullable=True,
        index=True,
    )
    client_id = db.Column(
        db.Integer,
        db.ForeignKey("clients.id", name="fk_appointments_client_id_clients"),
        nullable=False,
        index=True,
    )
    staff_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", name="fk_appointments_staff_user_id_users"),
        nullable=True,
        index=True,
    )
    date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    duration_minutes = db.Column(db.Integer, nullable=False, default=30)
    appointment_type = db.Column(db.String(20), nullable=False, default="fitting")
    notes = db.Column(db.Text, nullable=True)
    confirmed = db.Column(db.Boolean, nullable=False, default=False)

    client = db.relationship(
        "Client", backref=db.backref("appointments", order_by="Appointment.date.desc()")
    )
    order = db.relationship(
        "Order",
        backref=db.backref(
            "appointments", order_by="Appointment.date.desc(), Appointment.start_time"
        ),
    )
    staff = db.relationship("User", foreign_keys=[staff_user_id])

    def __repr__(self):
        return f"<Appointment {self.appointment_type} {self.date} {self.start_time}>"
