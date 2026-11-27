"""
City Care Hospital Management System
Pure Python console project (standard library only, single file).

Run   : python hospital_system.py
Login : admin / admin123   (menu option 14 loads demo data)
"""
import argparse
import csv
import functools
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import statistics
import time
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import Enum
from functools import reduce
from pathlib import Path

# ======================================================================
# CUSTOM EXCEPTIONS
# ======================================================================
class HospitalError(Exception):
    """Base class for all hospital related errors."""


class ValidationError(HospitalError):
    """Raised when user input is invalid."""


class InvalidPatientIDError(HospitalError):
    """Raised when a patient ID is wrong or not found."""


class InvalidDoctorIDError(HospitalError):
    """Raised when a doctor ID is wrong or not found."""


class DoctorNotAvailableError(HospitalError):
    """Raised when the doctor / slot is not available."""


class AppointmentError(HospitalError):
    """Raised for any appointment related problem."""


class DuplicateRecordError(HospitalError):
    """Raised when the same record is added twice."""


class AuthenticationError(HospitalError):
    """Raised when login fails or login is required."""


class StorageError(HospitalError):
    """Raised when a data file cannot be read or written."""


# ======================================================================
# LOGGER (audit log)
# ======================================================================
DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("hospital")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(DATA_DIR / "hospital.log", encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )
    logger.addHandler(handler)
    logger.propagate = False


# ======================================================================
# VALIDATORS (regex, datetime)
# ======================================================================
PHONE_RE = re.compile(r"^[6-9]\d{9}$")
EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,49}$")
PATIENT_ID_RE = re.compile(r"^P\d{4}$")
DOCTOR_ID_RE = re.compile(r"^D\d{3}$")
APPOINTMENT_ID_RE = re.compile(r"^A\d{4}$")
SLOT_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

GENDERS = {"M": "Male", "F": "Female", "O": "Other"}


def validate_name(name):
    name = str(name).strip()
    if not NAME_RE.match(name):
        raise ValidationError("Name must be 2-50 letters (spaces, . ' - allowed).")
    return name.title()


def validate_phone(phone):
    phone = str(phone).strip()
    if not PHONE_RE.match(phone):
        raise ValidationError("Phone must be 10 digits and start with 6, 7, 8 or 9.")
    return phone


def validate_email(email):
    email = str(email).strip()
    if email and not EMAIL_RE.match(email):
        raise ValidationError("Invalid email address.")
    return email


def validate_age(age):
    try:
        age = int(age)
    except (TypeError, ValueError):
        raise ValidationError("Age must be a number.")
    if not 0 <= age <= 120:
        raise ValidationError("Age must be between 0 and 120.")
    return age


def validate_gender(gender):
    key = str(gender).strip().upper()[:1]
    if key not in GENDERS:
        raise ValidationError("Gender must be M, F or O.")
    return GENDERS[key]


def validate_slot(slot):
    slot = str(slot).strip()
    if not SLOT_RE.match(slot):
        raise ValidationError("Slot must be in HH:MM format (e.g. 09:00).")
    return slot


def validate_date(text):
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValidationError("Date must be in YYYY-MM-DD format.")


def validate_future_date(text):
    d = validate_date(text)
    if d < date.today():
        raise ValidationError("Date cannot be in the past.")
    return d


def validate_amount(value, allow_zero=False):
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValidationError("Amount must be a number.")
    if amount < 0 or (amount == 0 and not allow_zero):
        raise ValidationError("Amount must be greater than zero.")
    return amount.quantize(Decimal("0.01"))


# ======================================================================
# DECORATORS
# ======================================================================
def login_required(func):
    """Allow the method only after the admin has logged in."""

    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        if not self.logged_in:
            raise AuthenticationError("Please login first.")
        return func(self, *args, **kwargs)

    return wrapper


def log_activity(func):
    """Write the action to the audit log (success and failure)."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
            logger.info("%s completed", func.__name__)
            return result
        except Exception as exc:
            logger.error("%s failed: %s", func.__name__, exc)
            raise

    return wrapper


def timer(func):
    """Log how long a function took."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = func(*args, **kwargs)
        logger.info("%s took %.4f sec", func.__name__, time.perf_counter() - start)
        return result

    return wrapper


# ======================================================================
# ENUMS
# ======================================================================
class Department(Enum):
    GENERAL = "General Medicine"
    CARDIOLOGY = "Cardiology"
    ORTHOPEDICS = "Orthopedics"
    PEDIATRICS = "Pediatrics"
    DERMATOLOGY = "Dermatology"
    ENT = "ENT"


class AppointmentStatus(Enum):
    BOOKED = "Booked"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class BloodGroup(Enum):
    A_POS = "A+"
    A_NEG = "A-"
    B_POS = "B+"
    B_NEG = "B-"
    O_POS = "O+"
    O_NEG = "O-"
    AB_POS = "AB+"
    AB_NEG = "AB-"


# ======================================================================
# PERSON (abstract base class)
# ======================================================================
class Person(ABC):
    def __init__(self, name, age, gender, phone):
        self.name = validate_name(name)
        self.age = validate_age(age)
        self.gender = validate_gender(gender)
        self._phone = validate_phone(phone)  # encapsulation: private attribute

    @property
    def phone(self):
        return self._phone

    @phone.setter
    def phone(self, value):
        self._phone = validate_phone(value)  # validated every time it changes

    @abstractmethod
    def role(self):
        """Return 'Patient' or 'Doctor' (polymorphism)."""

    @abstractmethod
    def to_dict(self):
        """Convert the object to a dict for JSON storage."""

    def __str__(self):
        return f"{self.role()}: {self.name} ({self.age}, {self.gender})"


# ======================================================================
# PATIENT
# ======================================================================
class Patient(Person):
    def __init__(self, patient_id, name, age, gender, phone, blood_group, email="", history=None):
        super().__init__(name, age, gender, phone)
        self.patient_id = patient_id
        self.blood_group = self._check_blood_group(blood_group)
        self.email = validate_email(email)
        self.history = history or []  # list of dicts (visit records)

    @staticmethod
    def _check_blood_group(value):
        value = str(value).strip().upper()
        if value not in {b.value for b in BloodGroup}:
            raise ValidationError("Blood group must be one of A+, A-, B+, B-, O+, O-, AB+, AB-.")
        return value

    def role(self):
        return "Patient"

    def add_history(self, record):
        self.history.append(record)

    def to_dict(self):
        return {
            "patient_id": self.patient_id, "name": self.name, "age": self.age,
            "gender": self.gender, "phone": self.phone, "blood_group": self.blood_group,
            "email": self.email, "history": self.history,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(d["patient_id"], d["name"], d["age"], d["gender"], d["phone"],
                   d["blood_group"], d.get("email", ""), d.get("history", []))


# ======================================================================
# DOCTOR
# ======================================================================
DEFAULT_SLOTS = ["09:00", "10:00", "11:00", "12:00", "14:00", "15:00", "16:00"]


class Doctor(Person):
    def __init__(self, doctor_id, name, age, gender, phone, department, fee, slots=None):
        super().__init__(name, age, gender, phone)
        self.doctor_id = doctor_id
        self.department = department  # Department enum
        self.fee = Decimal(str(fee))
        self.slots = list(slots) if slots else list(DEFAULT_SLOTS)

    def role(self):
        return "Doctor"

    def __str__(self):
        return f"Dr. {self.name} ({self.department.value}) - Fee Rs.{self.fee}"

    def to_dict(self):
        return {
            "doctor_id": self.doctor_id, "name": self.name, "age": self.age,
            "gender": self.gender, "phone": self.phone, "department": self.department.name,
            "fee": str(self.fee), "slots": self.slots,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(d["doctor_id"], d["name"], d["age"], d["gender"], d["phone"],
                   Department[d["department"]], d["fee"], d["slots"])


# ======================================================================
# APPOINTMENT (dataclass)
# ======================================================================
@dataclass
class Appointment:
    appointment_id: str
    patient_id: str
    doctor_id: str
    date: str          # YYYY-MM-DD
    slot: str          # HH:MM
    reason: str
    status: AppointmentStatus = AppointmentStatus.BOOKED

    def to_dict(self):
        data = asdict(self)
        data["status"] = self.status.value
        return data

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
        d["status"] = AppointmentStatus(d["status"])
        return cls(**d)


# ======================================================================
# BILL (dataclass, Decimal)
# ======================================================================
GST_RATE = Decimal("0.05")  # 5% GST (demo value)
TWO_PLACES = Decimal("0.01")


@dataclass
class Bill:
    bill_id: str
    appointment_id: str
    patient_id: str
    date: str
    consultation_fee: Decimal
    medicine_charges: Decimal
    room_charges: Decimal

    def subtotal(self):
        return self.consultation_fee + self.medicine_charges + self.room_charges

    def gst(self):
        return (self.subtotal() * GST_RATE).quantize(TWO_PLACES)

    def total(self):
        return (self.subtotal() + self.gst()).quantize(TWO_PLACES)

    def invoice_text(self, patient_name, doctor_name):
        line = "-" * 44
        return (
            f"{'CITY CARE HOSPITAL':^44}\n{line}\n"
            f"Bill No     : {self.bill_id}\n"
            f"Date        : {self.date}\n"
            f"Patient     : {patient_name} ({self.patient_id})\n"
            f"Doctor      : Dr. {doctor_name}\n{line}\n"
            f"Consultation  : Rs.{self.consultation_fee:>10}\n"
            f"Medicines     : Rs.{self.medicine_charges:>10}\n"
            f"Room charges  : Rs.{self.room_charges:>10}\n"
            f"GST (5%)      : Rs.{self.gst():>10}\n{line}\n"
            f"TOTAL         : Rs.{self.total():>10}\n"
        )

    def to_dict(self):
        return {
            "bill_id": self.bill_id, "appointment_id": self.appointment_id,
            "patient_id": self.patient_id, "date": self.date,
            "consultation_fee": str(self.consultation_fee),
            "medicine_charges": str(self.medicine_charges),
            "room_charges": str(self.room_charges),
        }

    @classmethod
    def from_dict(cls, d):
        return cls(d["bill_id"], d["appointment_id"], d["patient_id"], d["date"],
                   Decimal(d["consultation_fee"]), Decimal(d["medicine_charges"]),
                   Decimal(d["room_charges"]))


# ======================================================================
# STORAGE (file handling)
# ======================================================================
class Storage:
    def __init__(self, data_dir):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)

    def load(self, name, default):
        path = self.dir / f"{name}.json"
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except json.JSONDecodeError:
            raise StorageError(f"{path.name} is corrupted.")

    def save(self, name, data):
        path = self.dir / f"{name}.json"
        temp = path.with_suffix(".tmp")
        try:
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            temp.replace(path)  # safe write: old file stays if writing fails
        except OSError as exc:
            raise StorageError(f"Could not save {path.name}: {exc}")

    def write_text(self, subfolder, filename, text):
        folder = self.dir / subfolder
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        path.write_text(text, encoding="utf-8")
        return path

    def export_csv(self, filename, rows, fieldnames):
        folder = self.dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def backup(self):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.dir / "backups" / f"backup_{stamp}"
        target.mkdir(parents=True, exist_ok=True)
        for file in self.dir.glob("*.json"):
            shutil.copy2(file, target / file.name)
        return target


# ======================================================================
# HOSPITAL (main business logic)
# ======================================================================


def _hash_password(password, salt_hex):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 100_000
    ).hex()


class Hospital:
    def __init__(self, data_dir=DATA_DIR):
        self.storage = Storage(data_dir)
        self.logged_in = False
        self.patients = {}
        self.doctors = {}
        self.appointments = {}
        self.bills = {}
        self._load()
        self._ensure_admin()

    # ---------------- storage ----------------
    def _load(self):
        self.patients = {d["patient_id"]: Patient.from_dict(d)
                         for d in self.storage.load("patients", [])}
        self.doctors = {d["doctor_id"]: Doctor.from_dict(d)
                        for d in self.storage.load("doctors", [])}
        self.appointments = {d["appointment_id"]: Appointment.from_dict(d)
                             for d in self.storage.load("appointments", [])}
        self.bills = {d["bill_id"]: Bill.from_dict(d)
                      for d in self.storage.load("bills", [])}

    @timer
    def save(self):
        self.storage.save("patients", [p.to_dict() for p in self.patients.values()])
        self.storage.save("doctors", [d.to_dict() for d in self.doctors.values()])
        self.storage.save("appointments", [a.to_dict() for a in self.appointments.values()])
        self.storage.save("bills", [b.to_dict() for b in self.bills.values()])

    # ---------------- authentication ----------------
    def _ensure_admin(self):
        admin = self.storage.load("admin", None)
        if admin is None:  # first run: create default admin / admin123
            salt = os.urandom(8).hex()
            admin = {"username": "admin", "salt": salt,
                     "hash": _hash_password("admin123", salt)}
            self.storage.save("admin", admin)
        self._admin = admin

    @log_activity
    def login(self, username, password):
        ok_user = hmac.compare_digest(username, self._admin["username"])
        ok_pass = hmac.compare_digest(
            _hash_password(password, self._admin["salt"]), self._admin["hash"])
        if not (ok_user and ok_pass):
            raise AuthenticationError("Wrong username or password.")
        self.logged_in = True

    def logout(self):
        self.logged_in = False

    # ---------------- helpers ----------------
    @staticmethod
    def _next_id(prefix, keys, width):
        numbers = [int(k[1:]) for k in keys]
        return f"{prefix}{max(numbers, default=0) + 1:0{width}d}"

    def get_patient(self, patient_id):
        patient_id = patient_id.strip().upper()
        if not PATIENT_ID_RE.match(patient_id) or patient_id not in self.patients:
            raise InvalidPatientIDError(f"Patient '{patient_id}' not found (format: P0001).")
        return self.patients[patient_id]

    def get_doctor(self, doctor_id):
        doctor_id = doctor_id.strip().upper()
        if not DOCTOR_ID_RE.match(doctor_id) or doctor_id not in self.doctors:
            raise InvalidDoctorIDError(f"Doctor '{doctor_id}' not found (format: D001).")
        return self.doctors[doctor_id]

    def get_appointment(self, appointment_id):
        appointment_id = appointment_id.strip().upper()
        if not APPOINTMENT_ID_RE.match(appointment_id) or appointment_id not in self.appointments:
            raise AppointmentError(f"Appointment '{appointment_id}' not found (format: A0001).")
        return self.appointments[appointment_id]

    # ---------------- patients ----------------
    @login_required
    @log_activity
    def register_patient(self, name, age, gender, phone, blood_group, email=""):
        pid = self._next_id("P", self.patients, 4)
        patient = Patient(pid, name, age, gender, phone, blood_group, email)
        for p in self.patients.values():
            if p.name == patient.name and p.phone == patient.phone:
                raise DuplicateRecordError(f"{p.name} is already registered as {p.patient_id}.")
        self.patients[pid] = patient
        self.save()
        return patient

    @login_required
    def iter_patients(self, keyword=""):
        """Generator: yields matching patients one by one."""
        keyword = keyword.strip().lower()
        for patient in sorted(self.patients.values(), key=lambda p: p.patient_id):
            if keyword in patient.name.lower() or keyword in patient.patient_id.lower():
                yield patient

    @login_required
    @log_activity
    def update_patient_phone(self, patient_id, new_phone):
        patient = self.get_patient(patient_id)
        patient.phone = validate_phone(new_phone)
        self.save()
        return patient

    # ---------------- doctors ----------------
    @login_required
    @log_activity
    def add_doctor(self, name, age, gender, phone, department, fee, slots=None):
        fee = validate_amount(fee)
        if slots:
            slots = [validate_slot(s) for s in slots]
        did = self._next_id("D", self.doctors, 3)
        doctor = Doctor(did, name, age, gender, phone, department, fee, slots)
        self.doctors[did] = doctor
        self.save()
        return doctor

    @login_required
    def doctors_by_department(self, department):
        return list(filter(lambda d: d.department == department, self.doctors.values()))

    @login_required
    def available_slots(self, doctor_id, date_str):
        doctor = self.get_doctor(doctor_id)
        validate_date(date_str)
        booked = {a.slot for a in self.appointments.values()
                  if a.doctor_id == doctor.doctor_id and a.date == date_str
                  and a.status == AppointmentStatus.BOOKED}
        return [s for s in doctor.slots if s not in booked]

    # ---------------- appointments ----------------
    def _check_slot(self, doctor_id, patient_id, date_str, slot, ignore_id=None):
        """Common checks for booking and rescheduling."""
        validate_future_date(date_str)
        slot = validate_slot(slot)
        doctor = self.get_doctor(doctor_id)
        if slot not in doctor.slots:
            raise DoctorNotAvailableError(
                f"Dr. {doctor.name} does not work at {slot}. Slots: {', '.join(doctor.slots)}")
        for a in self.appointments.values():
            if a.appointment_id == ignore_id or a.status != AppointmentStatus.BOOKED:
                continue
            if a.date == date_str and a.slot == slot:
                if a.doctor_id == doctor_id:
                    raise DoctorNotAvailableError(f"Dr. {doctor.name} is already booked at {slot} on {date_str}.")
                if a.patient_id == patient_id:
                    raise AppointmentError("Patient already has another appointment at that time.")
        return slot

    @login_required
    @log_activity
    def book_appointment(self, patient_id, doctor_id, date_str, slot, reason):
        patient = self.get_patient(patient_id)
        doctor = self.get_doctor(doctor_id)
        slot = self._check_slot(doctor.doctor_id, patient.patient_id, date_str, slot)
        aid = self._next_id("A", self.appointments, 4)
        appt = Appointment(aid, patient.patient_id, doctor.doctor_id, date_str, slot, reason.strip() or "Checkup")
        self.appointments[aid] = appt
        self.save()
        return appt

    @login_required
    @log_activity
    def cancel_appointment(self, appointment_id):
        appt = self.get_appointment(appointment_id)
        if appt.status != AppointmentStatus.BOOKED:
            raise AppointmentError(f"Only booked appointments can be cancelled (this one is {appt.status.value}).")
        appt.status = AppointmentStatus.CANCELLED
        self.save()
        return appt

    @login_required
    @log_activity
    def reschedule_appointment(self, appointment_id, new_date, new_slot):
        appt = self.get_appointment(appointment_id)
        if appt.status != AppointmentStatus.BOOKED:
            raise AppointmentError("Only booked appointments can be rescheduled.")
        new_slot = self._check_slot(appt.doctor_id, appt.patient_id, new_date, new_slot,
                                    ignore_id=appt.appointment_id)
        appt.date, appt.slot = new_date, new_slot
        self.save()
        return appt

    @login_required
    @log_activity
    def complete_appointment(self, appointment_id, diagnosis, prescription,
                             medicine_charges="0", room_charges="0"):
        """Finish a visit: save history, write prescription file, create bill."""
        appt = self.get_appointment(appointment_id)
        if appt.status != AppointmentStatus.BOOKED:
            raise AppointmentError("Only booked appointments can be completed.")
        patient, doctor = self.get_patient(appt.patient_id), self.get_doctor(appt.doctor_id)
        medicine = validate_amount(medicine_charges, allow_zero=True)
        room = validate_amount(room_charges, allow_zero=True)

        appt.status = AppointmentStatus.COMPLETED
        patient.add_history({
            "appointment_id": appt.appointment_id, "date": appt.date,
            "doctor": doctor.name, "department": doctor.department.value,
            "diagnosis": diagnosis, "prescription": prescription,
        })
        bill = Bill(self._next_id("B", self.bills, 4), appt.appointment_id, patient.patient_id,
                    appt.date, doctor.fee, medicine, room)
        self.bills[bill.bill_id] = bill

        self.storage.write_text(
            "prescriptions", f"{appt.appointment_id}_{patient.patient_id}.txt",
            f"PRESCRIPTION\nDate: {appt.date}\nPatient: {patient.name} ({patient.patient_id})\n"
            f"Doctor: Dr. {doctor.name} ({doctor.department.value})\n"
            f"Diagnosis: {diagnosis}\nMedicines: {prescription}\n")
        self.storage.write_text("invoices", f"{bill.bill_id}.txt",
                                bill.invoice_text(patient.name, doctor.name))
        self.save()
        return bill

    # ---------------- reports ----------------
    @login_required
    def patient_history(self, patient_id):
        return self.get_patient(patient_id).history

    @login_required
    def daily_report(self, date_str):
        validate_date(date_str)
        return [a for a in self.appointments.values() if a.date == date_str]

    @login_required
    def department_report(self):
        """Counter: appointments per department (cancelled ones ignored)."""
        return Counter(
            self.doctors[a.doctor_id].department.value
            for a in self.appointments.values() if a.status != AppointmentStatus.CANCELLED)

    @login_required
    def doctor_workload(self):
        """defaultdict: appointments per doctor."""
        workload = defaultdict(int)
        for a in self.appointments.values():
            if a.status != AppointmentStatus.CANCELLED:
                workload[f"Dr. {self.doctors[a.doctor_id].name}"] += 1
        return dict(workload)

    @login_required
    def revenue_report(self):
        totals = [b.total() for b in self.bills.values()]
        grand_total = reduce(lambda x, y: x + y, totals, Decimal("0.00"))
        average = statistics.mean(totals).quantize(Decimal("0.01")) if totals else Decimal("0.00")
        per_doctor = defaultdict(lambda: Decimal("0.00"))
        for b in self.bills.values():
            per_doctor[f"Dr. {self.doctors[self.appointments[b.appointment_id].doctor_id].name}"] += b.total()
        return {"bills": len(totals), "total": grand_total, "average": average,
                "per_doctor": dict(per_doctor)}

    # ---------------- export / backup ----------------
    @login_required
    @log_activity
    def export_appointments_csv(self):
        rows = [{**a.to_dict(), "patient": self.patients[a.patient_id].name,
                 "doctor": self.doctors[a.doctor_id].name}
                for a in self.appointments.values()]
        fields = ["appointment_id", "patient_id", "patient", "doctor_id", "doctor",
                  "date", "slot", "reason", "status"]
        return self.storage.export_csv("appointments.csv", rows, fields)

    @login_required
    @log_activity
    def backup(self):
        return self.storage.backup()


# ======================================================================
# SAMPLE DATA
# ======================================================================
def load_sample_data(hospital):
    d1 = hospital.add_doctor("Ravi Kumar", 45, "M", "9876543210", Department.GENERAL, "500")
    d2 = hospital.add_doctor("Sneha Reddy", 38, "F", "9876501234", Department.CARDIOLOGY, "900")
    d3 = hospital.add_doctor("Anil Varma", 50, "M", "9123456780", Department.ORTHOPEDICS, "700")
    p1 = hospital.register_patient("Lakshmi Devi", 34, "F", "9000011111", "O+", "lakshmi@example.com")
    p2 = hospital.register_patient("Suresh Babu", 52, "M", "9000022222", "B+")
    p3 = hospital.register_patient("Anitha", 8, "F", "9000033333", "A+")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    hospital.book_appointment(p1.patient_id, d1.doctor_id, tomorrow, "09:00", "Fever and cold")
    hospital.book_appointment(p2.patient_id, d2.doctor_id, tomorrow, "10:00", "Chest pain checkup")
    hospital.book_appointment(p3.patient_id, d1.doctor_id, tomorrow, "10:00", "Cough")


# ======================================================================
# CONSOLE MENU (main program)
# ======================================================================
LINE = "=" * 60


def ask(prompt):
    return input(prompt).strip()


def choose_department():
    departments = list(Department)
    for i, dept in enumerate(departments, 1):
        print(f"   {i}. {dept.value}")
    return departments[int(ask("Choose department number: ")) - 1]


def show_patients(patients):
    print(f"{'ID':<8}{'Name':<22}{'Age':<6}{'Gender':<9}{'Blood':<7}{'Phone'}")
    print("-" * 60)
    count = 0
    for p in patients:
        print(f"{p.patient_id:<8}{p.name:<22}{p.age:<6}{p.gender:<9}{p.blood_group:<7}{p.phone}")
        count += 1
    if count == 0:
        print("No patients found.")


def show_doctors(doctors):
    for d in doctors:
        print(f"{d.doctor_id}  {d}")
    if not doctors:
        print("No doctors found.")


# ---------------- menu actions ----------------
def register_patient(h):
    print("Blood groups:", ", ".join(b.value for b in BloodGroup))
    patient = h.register_patient(
        ask("Name: "), ask("Age: "), ask("Gender (M/F/O): "), ask("Phone: "),
        ask("Blood group: "), ask("Email (optional): "))
    print(f"Registered! Patient ID = {patient.patient_id}")


def search_patients(h):
    show_patients(h.iter_patients(ask("Search by name/ID (Enter = all): ")))


def update_phone(h):
    p = h.update_patient_phone(ask("Patient ID: "), ask("New phone: "))
    print(f"Phone updated for {p.name}.")


def add_doctor(h):
    dept = choose_department()
    slots = ask("Slots like 09:00,10:00 (Enter = default): ")
    slots = [s.strip() for s in slots.split(",")] if slots else None
    d = h.add_doctor(ask("Name: "), ask("Age: "), ask("Gender (M/F/O): "),
                     ask("Phone: "), dept, ask("Consultation fee: "), slots)
    print(f"Doctor added! Doctor ID = {d.doctor_id}")


def view_doctors(h):
    choice = ask("Department filter? (y/n): ").lower()
    if choice == "y":
        show_doctors(h.doctors_by_department(choose_department()))
    else:
        show_doctors(list(h.doctors.values()))


def book(h):
    pid, did = ask("Patient ID: "), ask("Doctor ID: ")
    day = ask("Date (YYYY-MM-DD): ")
    print("Free slots:", ", ".join(h.available_slots(did, day)) or "none")
    appt = h.book_appointment(pid, did, day, ask("Slot (HH:MM): "), ask("Reason: "))
    print(f"Booked! Appointment ID = {appt.appointment_id} on {appt.date} at {appt.slot}")


def cancel(h):
    h.cancel_appointment(ask("Appointment ID: "))
    print("Appointment cancelled.")


def reschedule(h):
    appt = h.reschedule_appointment(ask("Appointment ID: "), ask("New date (YYYY-MM-DD): "),
                                    ask("New slot (HH:MM): "))
    print(f"Rescheduled to {appt.date} at {appt.slot}.")


def complete(h):
    bill = h.complete_appointment(
        ask("Appointment ID: "), ask("Diagnosis: "), ask("Prescription: "),
        ask("Medicine charges (0 if none): ") or "0", ask("Room charges (0 if none): ") or "0")
    patient, appt = h.get_patient(bill.patient_id), h.appointments[bill.appointment_id]
    print("\n" + bill.invoice_text(patient.name, h.get_doctor(appt.doctor_id).name))
    print("Prescription and invoice files saved in data/ folder.")


def history(h):
    records = h.patient_history(ask("Patient ID: "))
    for r in records:
        print(f"{r['date']} | Dr. {r['doctor']} ({r['department']}) | "
              f"{r['diagnosis']} | Rx: {r['prescription']}")
    if not records:
        print("No history yet.")


def reports(h):
    print("1. Daily report  2. Department-wise  3. Doctor workload  4. Revenue")
    choice = ask("Choose: ")
    if choice == "1":
        day = ask("Date (YYYY-MM-DD, Enter = today): ") or date.today().isoformat()
        rows = h.daily_report(day)
        for a in rows:
            print(f"{a.appointment_id} | {a.slot} | {a.patient_id} -> {a.doctor_id} | {a.status.value}")
        print(f"Total on {day}: {len(rows)}")
    elif choice == "2":
        for dept, count in h.department_report().most_common():
            print(f"{dept:<20}{count}")
    elif choice == "3":
        for doctor, count in h.doctor_workload().items():
            print(f"{doctor:<20}{count}")
    elif choice == "4":
        r = h.revenue_report()
        print(f"Bills: {r['bills']} | Total: Rs.{r['total']} | Average: Rs.{r['average']}")
        for doctor, amount in r["per_doctor"].items():
            print(f"  {doctor:<20}Rs.{amount}")
    else:
        print("Invalid choice.")


def export_csv(h):
    print("CSV saved:", h.export_appointments_csv())


def backup(h):
    print("Backup created:", h.backup())


def sample(h):
    if h.doctors or h.patients:
        print("Sample data can be loaded only on an empty database.")
        return
    load_sample_data(h)
    print("Sample doctors, patients and appointments loaded.")


MENU = {
    "1": ("Register patient", register_patient),
    "2": ("Search / view patients", search_patients),
    "3": ("Update patient phone", update_phone),
    "4": ("Add doctor", add_doctor),
    "5": ("View doctors", view_doctors),
    "6": ("Book appointment", book),
    "7": ("Cancel appointment", cancel),
    "8": ("Reschedule appointment", reschedule),
    "9": ("Complete visit (prescription + bill)", complete),
    "10": ("Patient medical history", history),
    "11": ("Reports", reports),
    "12": ("Export appointments to CSV", export_csv),
    "13": ("Backup data", backup),
    "14": ("Load sample data (demo)", sample),
    "0": ("Logout and exit", None),
}


def login(h):
    for attempt in range(1, 4):
        try:
            h.login(ask("Username: "), ask("Password: "))
            print("Login successful.\n")
            return True
        except AuthenticationError as exc:
            print(f"{exc} (attempt {attempt}/3)")
    print("Too many failed attempts.")
    return False


def main():
    parser = argparse.ArgumentParser(description="Hospital Management System")
    parser.add_argument("--data-dir", default=str(DATA_DIR), help="folder for data files")
    args = parser.parse_args()

    hospital = Hospital(args.data_dir)
    print(LINE + "\n        CITY CARE HOSPITAL MANAGEMENT SYSTEM\n" + LINE)
    print("Default login -> username: admin | password: admin123")
    if not login(hospital):
        return

    while True:
        print("\n" + LINE)
        for key, (title, _) in MENU.items():
            print(f" {key:>2}. {title}")
        choice = ask("Enter choice: ")
        if choice == "0":
            hospital.logout()
            print("Goodbye!")
            break
        if choice not in MENU:
            print("Invalid choice, try again.")
            continue
        try:
            MENU[choice][1](hospital)
        except HospitalError as exc:
            print(f"Error: {exc}")
        except (ValueError, IndexError):
            print("Error: invalid input, please try again.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nProgram closed.")

