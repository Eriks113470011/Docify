"""Equivalent MongoDB operations and an independent SQL result oracle."""
from __future__ import annotations

import random

from .workload_data import FIELDS, identifier
from .workload_design import CSV_LAYOUT, QUERY_NAMES

RESULT_LIMIT = 100


def parameters(connection, config, query, index):
    rng = random.Random(config.seed + QUERY_NAMES.index(query)*1_000_003 + index*104729)
    row = dict(connection.execute("SELECT * FROM enrollments WHERE enrollment_id=?", (identifier("E",config.seed,rng.randrange(config.enrollments)),)).fetchone())
    row.update(new_grade=(row["grade"]+7)%101, inserted_id=f"NEW_{config.seed}_{index:08d}")
    if query == "student_lookup": row["student_id"] = identifier("S",config.seed,rng.randrange(config.students))
    return row


def oracle(connection, query, p):
    if query == "student_lookup":
        rows = connection.execute("SELECT student_id,name,email,department FROM students WHERE student_id=?",(p["student_id"],))
    elif query == "transcript":
        rows = connection.execute('''SELECT e.enrollment_id,e.student_id,e.course_id,e.term,e.grade,
            c.title course_title,c.credits,c.department course_department FROM enrollments e JOIN courses c USING(course_id)
            WHERE e.student_id=? ORDER BY e.enrollment_id LIMIT ?''',(p["student_id"],RESULT_LIMIT))
    elif query == "roster":
        rows = connection.execute('''SELECT e.enrollment_id,e.student_id,e.course_id,e.term,e.grade,
            s.name student_name,s.email,s.department student_department FROM enrollments e JOIN students s USING(student_id)
            WHERE e.course_id=? ORDER BY e.enrollment_id LIMIT ?''',(p["course_id"],RESULT_LIMIT))
    elif query == "term_summary":
        rows = connection.execute('''SELECT c.department department,COUNT(*) count,SUM(e.grade) sum_grade
            FROM enrollments e JOIN courses c USING(course_id) WHERE e.term=? GROUP BY c.department ORDER BY c.department''',(p["term"],))
    else: raise ValueError("Writes have explicit acknowledgement and state checks")
    return [dict(row) for row in rows]


def enrollment_pipeline(layout, query, p):
    key = "student_id" if query == "transcript" else "course_id" if query == "roster" else "term"
    match = {key:p[key]}
    if layout == "referenced": return "enrollments", [{"$match":match}]
    axis = "student" if layout == "student-embedded" else "course"
    table = axis + "s"
    root_match = {"_id":p[axis+"_id"]} if key == axis+"_id" else {"enrollments."+key:p[key]}
    projection = {"_id":0, **{field:"$enrollments."+field for field in FIELDS["enrollments"]},
        "_"+axis:{field:"$"+field for field in FIELDS[table]}}
    return table,[{"$match":root_match},{"$unwind":"$enrollments"},{"$match":{"enrollments."+key:p[key]}},{"$project":projection}]


def query_pipeline(layout, query, p, *, source_fields=None):
    if query not in {"transcript","roster","term_summary"}: raise ValueError("Unsupported aggregation query")
    if layout == CSV_LAYOUT:
        fields = source_fields['enrollments']
        key = 'student_id' if query == 'transcript' else 'course_id' if query == 'roster' else 'term'
        collection = 'enrollments'
        pipeline = [{'$match':{fields[key]:p[key]}},
            {'$project':{'_id':0,**{f:'$'+fields[f] for f in FIELDS['enrollments']}}}]
    else:
        collection,pipeline = enrollment_pipeline(layout,query,p)
    axis = "student" if query == "roster" else "course"
    parent_fields = source_fields[axis+'s'] if layout == CSV_LAYOUT else {f:f for f in FIELDS[axis+'s']}
    if layout != axis+"-embedded":
        foreign = parent_fields[axis+'_id'] if layout == CSV_LAYOUT else '_id'
        pipeline += [{"$lookup":{"from":axis+"s","localField":axis+"_id","foreignField":foreign,"as":"_"+axis}}, {"$unwind":"$_"+axis}]
    if query == "term_summary":
        pipeline += [{"$group":{"_id":"$_course."+parent_fields['department'],"count":{"$sum":1},"sum_grade":{"$sum":"$grade"}}},
            {"$project":{"_id":0,"department":"$_id","count":1,"sum_grade":1}},{"$sort":{"department":1}}]
    else:
        projection = {"_id":0, **{field:1 for field in FIELDS["enrollments"]}}
        outputs = {'student_name':'name','email':'email','student_department':'department'} if query == 'roster' else {'course_title':'title','credits':'credits','course_department':'department'}
        projection.update({out:'$_'+axis+'.'+parent_fields[field] for out,field in outputs.items()})
        pipeline += [{"$project":projection},{"$sort":{"enrollment_id":1}},{"$limit":RESULT_LIMIT}]
    return collection,pipeline


def read_command(layout, query, p, *, source_fields=None):
    if query == "student_lookup":
        fields = source_fields['students'] if layout == CSV_LAYOUT else None
        projection = {f:'$'+fields[f] for f in FIELDS['students']} if fields else {f:1 for f in FIELDS['students']}
        return {'find':'students','filter':{fields['student_id'] if fields else '_id':p['student_id']},'projection':{'_id':0,**projection}}
    collection,pipeline=query_pipeline(layout,query,p,source_fields=source_fields)
    return {'aggregate':collection,'pipeline':pipeline,'cursor':{}}


def execute_read(db, layout, query, p, *, timeout_ms, source_fields=None):
    command=read_command(layout,query,p,source_fields=source_fields)
    if 'find' in command:
        return list(db.students.find(command['filter'],command['projection']).max_time_ms(timeout_ms))
    collection,pipeline=command['aggregate'],command['pipeline']
    return list(db[collection].aggregate(pipeline,allowDiskUse=False,maxTimeMS=timeout_ms))


def mutate(db, layout, query, p, *, undo=False, source_fields=None):
    if query not in {"grade_update","enrollment_insert"}: raise ValueError("Unknown mutation")
    if layout == CSV_LAYOUT:
        fields=source_fields['enrollments']
        if query == 'grade_update':
            return db.enrollments.update_one({fields['enrollment_id']:p['enrollment_id']},
                {'$set':{fields['grade']:p['grade'] if undo else p['new_grade']}})
        if undo:return db.enrollments.delete_one({fields['enrollment_id']:p['inserted_id']})
        row={fields[f]:p[f] for f in FIELDS['enrollments']};row[fields['enrollment_id']]=p['inserted_id']
        return db.enrollments.insert_one(row)
    if layout == "referenced":
        if query == "grade_update":
            return db.enrollments.update_one({"_id":p["enrollment_id"]},{"$set":{"grade":p["grade"] if undo else p["new_grade"]}})
        if undo: return db.enrollments.delete_one({"_id":p["inserted_id"]})
        row={field:p[field] for field in FIELDS["enrollments"]};row["enrollment_id"]=p["inserted_id"]
        return db.enrollments.insert_one({"_id":p["inserted_id"],**row})
    axis = "student" if layout == "student-embedded" else "course"
    collection=db[axis+"s"];root={"_id":p[axis+"_id"]}
    if query == "grade_update":
        return collection.update_one({**root,"enrollments.enrollment_id":p["enrollment_id"]},
            {"$set":{"enrollments.$.grade":p["grade"] if undo else p["new_grade"]}})
    if undo: return collection.update_one(root,{"$pull":{"enrollments":{"enrollment_id":p["inserted_id"]}}})
    row={field:p[field] for field in FIELDS["enrollments"]};row["enrollment_id"]=p["inserted_id"]
    return collection.update_one(root,{"$push":{"enrollments":row}})


def enrollment_value(db, layout, p, key, *, source_fields=None):
    if layout == CSV_LAYOUT:
        fields=source_fields['enrollments']
        return db.enrollments.find_one({fields['enrollment_id']:key},{'_id':0,**{f:'$'+fields[f] for f in FIELDS['enrollments']}})
    if layout == "referenced": return db.enrollments.find_one({"_id":key},{"_id":0})
    axis="student" if layout=="student-embedded" else "course"
    root=db[axis+"s"].find_one({"_id":p[axis+"_id"],"enrollments.enrollment_id":key},{"_id":0,"enrollments":{"$elemMatch":{"enrollment_id":key}}})
    return root["enrollments"][0] if root else None
