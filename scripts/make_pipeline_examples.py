"""Synthetic next-batch fixtures for the v0.3 saved-pipeline demonstration."""
import json
from pathlib import Path

from openpyxl import Workbook


def main():
    root = Path(__file__).resolve().parents[1] / "docify/static/pipeline_demo"
    root.mkdir(parents=True, exist_ok=True)
    csv = "Student ID,First Name,Last Name,Email,GPA\n00101,Ana,Rivera,ana@example.test,3.8\n00102,Sam,Chen,sam@example.test,3.6\n00103,Jules,Patel,jules@example.test,2.9\n"
    (root / "students_october.csv").write_text(csv, encoding="utf-8")
    drift = csv.replace("Student ID,First Name,Last Name,Email,GPA", "Student No,First Name,Last Name,Email Address,GPA,Phone")
    drift = drift.replace("3.8\n", "3.8,555-0101\n").replace("3.6\n", "pending,555-0102\n").replace("2.9\n", "2.9,555-0103\n")
    (root / "students_drift.csv").write_text(drift, encoding="utf-8")
    addresses = [{"studentId": "00101", "street": "12 Maple Lane", "city": "Smithtown", "postalCode": "00501"},
                 {"studentId": "00102", "street": "24 Oak Street", "city": "Lake Grove", "postalCode": "11755"},
                 {"studentId": "00103", "street": "36 Pine Avenue", "city": "Centereach", "postalCode": "11720"}]
    (root / "home_addresses_october.json").write_text(json.dumps(addresses, indent=2), encoding="utf-8")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "October"
    for row in [["Student ID", "Enrollment ID", "Course", "Status", "Started"],
                ["00101", "E001", "Math", "Active", "2026-09-01"],
                ["00101", "E002", "English", "Active", "2026-09-02"],
                ["00102", "E003", "Biology", "Active", "2026-09-01"],
                ["00103", "E005", "Computer Science", "Active", "2026-10-01"],
                ["00999", "E004", "History", "Active", "2026-09-01"]]:
        sheet.append(row)
    workbook.save(root / "course_enrollments_october.xlsx")
    workbook.close()
    print(f"Wrote v0.3 pipeline fixtures to {root}")


if __name__ == "__main__":
    main()
