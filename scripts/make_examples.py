"""Reproduce the small workbook. All people and addresses are synthetic."""
from pathlib import Path
from shutil import copyfile

from openpyxl import Workbook

root = Path(__file__).resolve().parents[1]
workbook = Workbook()
sheet = workbook.active
sheet.title = "Enrollment"
sheet.append(["studentId", "firstName", "lastName", "emailAddress", "isActive", "gpa", "postalCode"])
sheet.append(["00107", "Alex", "Reed", "alex@example.test", "Y", 3.9, "11733"])
sheet.append(["00101", "Ana", "Rivera", "ana@example.test", "Y", 3.8, "00501"])
sheet.append(["00108", "Dana", "Cruz", "dana@example.test", "N", 4.6, "11790"])
workbook.save(root / "examples" / "updates.xlsx")
destination = root / "docify" / "static" / "demo"
destination.mkdir(parents=True, exist_ok=True)
for source, target in [("students.csv", "students.csv"), ("enrollment.json", "enrollment.json"), ("updates.xlsx", "updates.xlsx"), ("student-schema.json", "schema.json")]:
    copyfile(root / "examples" / source, destination / target)
print("Generated workbook and bundled demo fixtures")
