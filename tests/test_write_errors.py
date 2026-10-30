from docify.write_errors import validation_issues,write_failure
from datetime import datetime,timezone


def error_details(rule,**extra):
    return {"index":0,"code":121,"errmsg":"mongodb://private-host secret-password",
            "errInfo":{"failingDocumentId":"private-id","details":{"operatorName":"$jsonSchema","schemaRulesNotSatisfied":[
                {"operatorName":"properties","propertiesNotSatisfied":[{"propertyName":"gpa","description":"secret-password", "details":[{"operatorName":rule,**extra}]}]}]}}}


def test_type_explanation_uses_reviewed_value_and_ignores_raw_driver_text():
    entry={"document":{"student_id":"00103","gpa":"pending"},"source":{"file_name":"students.csv","location":"line 4","dataset_id":"source_1"}}
    failure=write_failure(error_details("bsonType",specifiedAs={"bsonType":["double","int"]},consideredType="string",consideredValue="secret-password",reason="private-host"),entry,"student_id")
    assert failure["issues"]==[{"field":"gpa","rule":"bsonType","expected":"double or int","received_type":"string","value_available":True,"received_value":"pending"}]
    assert failure["document"]==entry["document"] and failure["details_available"]
    assert not any(secret in str(failure) for secret in ("secret-password","private-host","private-id","mongodb://"))


def test_nested_array_paths_missing_fields_and_boundaries():
    error={"errInfo":{"details":{"operatorName":"properties","propertiesNotSatisfied":[{"propertyName":"enrollments","details":[
        {"operatorName":"items","itemsNotSatisfied":[{"index":0,"details":[
            {"operatorName":"properties","propertiesNotSatisfied":[{"propertyName":"credits","details":[{"operatorName":"minimum","specifiedAs":{"minimum":1}}]}]},
            {"operatorName":"required","missingProperties":["course"]}]}]}]}]}}}
    issues=validation_issues(error,{"enrollments":[{"credits":0}]})
    assert issues[0]["field"]=="enrollments.0.credits" and issues[0]["received_value"]==0
    assert issues[1]["field"]=="enrollments.0.course" and issues[1]["received_type"]=="missing"


def test_unknown_or_missing_details_fall_back_without_guesses():
    assert validation_issues({"errInfo":{"details":{"operatorName":"unknown","reason":"private text"}}},{})==[]
    failure=write_failure({"code":11000,"errmsg":"private index data"},{"document":{"id":"001"},"source":{}},"id")
    assert failure["issues"]==[] and "unique index" in failure["message"]
    assert "private index" not in str(failure)


def test_untrusted_rule_tree_is_bounded_and_malformed_values_are_safe():
    node={"operatorName":{},"consideredType":{},"details":[]}
    assert validation_issues({"errInfo":{"details":node}},{})==[]
    leaves=[{"propertyName":"field_"+str(i),"details":[{"operatorName":"pattern","specifiedAs":{"pattern":"secret-pattern"}}]} for i in range(1000)]
    result=validation_issues({"errInfo":{"details":{"propertiesNotSatisfied":leaves}}},{})
    assert len(result)==40 and "secret-pattern" not in str(result)
    deep={"details":{}}
    cursor=deep
    for _ in range(100):cursor["details"]={};cursor=cursor["details"]
    cursor.update(operatorName="required",missingProperties=["never_reached"])
    assert validation_issues({"errInfo":{"details":deep}},{})==[]


def test_long_display_values_are_truncated_but_download_document_is_complete():
    value="x"*1000
    entry={"document":{"gpa":value},"source":{}}
    failure=write_failure(error_details("bsonType",specifiedAs={"bsonType":"double"}),entry,"gpa")
    assert len(failure["issues"][0]["received_value"])==240
    assert failure["issues"][0]["value_truncated"]
    assert failure["document"]["gpa"]==value


def test_date_values_use_extended_json_in_explanations_and_downloads():
    entry={"document":{"gpa":datetime(2026,1,1,tzinfo=timezone.utc)},"source":{}}
    failure=write_failure(error_details("bsonType",specifiedAs={"bsonType":"string"},consideredType="date"),entry,"gpa")
    assert failure["issues"][0]["received_value"]=={"$date":"2026-01-01T00:00:00.000Z"}
    assert failure["document"]["gpa"]==failure["issues"][0]["received_value"]
