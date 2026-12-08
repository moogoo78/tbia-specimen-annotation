## Purpose

Lets a teacher organise a class of students to transcribe specimen records: assign each
student records with a goal, see their progress, and keep two people from transcribing one
assigned record at once — with every hold on a record ending by a known date.

## ADDED Requirements

### Requirement: Teacher flag

The system SHALL let an admin grant or revoke a teacher flag on any user, independently of
the user's role. Only a user with the flag, or an admin, SHALL be able to create a course.

#### Scenario: Admin grants the flag

- **WHEN** an admin sets the teacher flag on a contributor
- **THEN** that contributor can create a course and keeps their contributor role

#### Scenario: Non-teacher cannot create a course

- **WHEN** a signed-in user without the flag, who is not an admin, tries to create a course
- **THEN** the request is refused with 403

### Requirement: Courses and joining

A teacher SHALL be able to create a course with a title and an optional due date, and SHALL
receive an invite code for it. A signed-in user SHALL be able to join a course with its
invite code. The join screen SHALL state that the course's teacher will see the member's
name and progress. The teacher SHALL be able to regenerate the code, remove a member, and
archive the course.

#### Scenario: Student joins with a code

- **WHEN** a signed-in user submits a valid invite code
- **THEN** they become a member of that course, once, however many times they submit it

#### Scenario: Old code after regeneration

- **WHEN** a user submits a code that the teacher has since regenerated
- **THEN** the join is refused and no membership is created

### Requirement: Per-member goals

The teacher SHALL be able to set a goal, a number of records, for each member. A goal SHALL
NOT exceed 200.

#### Scenario: Goal over the cap

- **WHEN** a teacher sets a goal of 500
- **THEN** the request is refused with 400

### Requirement: Bulk assignment from an Explore filter

A teacher SHALL be able to assign records to a course using the same filter parameters as
the occurrence search. Each selected member SHALL be given records up to their goal minus
their open and completed tasks, taken in gaps-first order. A record that already has a task
in the course, or an open (live or expired) or completed task in any course, SHALL NOT be
assigned. The system SHALL store the assigned record ids, so a later
change to the data or the filter does not change what was assigned, and SHALL report how
many records each member received and how many were short.

#### Scenario: Topping up to the goal

- **WHEN** a member with a goal of 50 and 20 open tasks is filled from a filter with ample
  results
- **THEN** they receive 30 records, none of which was already locked

#### Scenario: Re-running after completions

- **WHEN** a teacher assigns from the same filter again after members completed tasks
- **THEN** no record that already has a task in the course, or a completed task in any
  course, is assigned, and the run is not short while the filter still matches untasked
  records

#### Scenario: Filter runs out

- **WHEN** a filter matches fewer unlocked records than the members need
- **THEN** the available records are dealt across members and the shortfall is reported

#### Scenario: Course lock cap

- **WHEN** an assignment would take the course past 2,000 live locks
- **THEN** it assigns only up to the cap and reports the rest as short

### Requirement: An open assignment locks its record until a set date

Each task SHALL carry an end date for its lock: the course due date, or 14 days after
assignment when the course has none, and never more than 60 days after assignment or
extension. A lock SHALL be live only while its task is open and its end date is in the
future; it SHALL end without any action when the date passes. It SHALL also end when the
task is completed, returned, released, or reassigned, when its member is removed, and when
its course is archived. A record SHALL have at most one live lock.

#### Scenario: Lock expires by itself

- **WHEN** a task's lock end date passes and nobody has acted on it
- **THEN** the record accepts new values from anyone, and the task remains on the student's
  list as expired

#### Scenario: Reassignment moves the lock

- **WHEN** the teacher reassigns an open task to another member
- **THEN** the lock now admits the new member, not the old one, with a newly computed end
  date

### Requirement: What a live lock blocks

While a record holds a live lock, the system SHALL refuse with 409, to every user other than
the task's assignee, the course's teacher and admins: posting a new annotation, posting a
draft annotation, changing the value of a posted annotation, creating an identification,
changing a posted identification, and requesting AI transcription of the record. The refusal
SHALL state the lock's end date and SHALL NOT identify the assignee.

#### Scenario: Another contributor posts on a locked record

- **WHEN** a contributor who is not the assignee posts an annotation on a locked record
- **THEN** it is refused with 409, and the detail gives the end date but no name

#### Scenario: Posting a draft saved earlier

- **WHEN** a contributor saved a draft before the lock and tries to post it during the lock
- **THEN** the post is refused with 409 and the draft is kept

#### Scenario: Assignee, teacher and admin

- **WHEN** the assignee, the course's teacher or an admin posts on a locked record
- **THEN** the post is accepted

### Requirement: What a lock never blocks

A live lock SHALL NOT prevent anyone from agreeing with a value already posted on the record
(posting the same value again), disagreeing or undoing a disagreement, verifying or
unverifying, withdrawing their own contribution, relicensing their own contribution, saving
a private draft, or requesting a label extraction proposal.

#### Scenario: Agreeing during a lock

- **WHEN** a contributor who is not the assignee posts, on a locked record, the same value
  someone already posted on that field
- **THEN** it is accepted, while a different value is refused with 409

#### Scenario: Relicensing during a lock

- **WHEN** a contributor changes the licence of their own annotation on a locked record
- **THEN** the change is accepted

#### Scenario: Curator verifies during a lock

- **WHEN** the holding institution's curator verifies a value on a locked record
- **THEN** the verification is accepted

### Requirement: A task completes when its student posts

When a task's assignee posts an annotation or an identification on the task's record, the
system SHALL mark the task completed in the same transaction, ending its lock, and SHALL link
the contribution to the task. A draft SHALL NOT complete a task.

#### Scenario: Auto-complete

- **WHEN** an assignee posts an annotation on a record they hold an open task for
- **THEN** the task is completed and the record accepts values from others again

#### Scenario: Draft does not complete

- **WHEN** an assignee saves a draft on the record
- **THEN** the task stays open and the lock stays live

### Requirement: Progress views

A member SHALL see their own open, expired and completed tasks, each lock's end date, and
their completed count against their goal, and SHALL be able to give an open task back. The
course's teacher and admins SHALL see every member's name, ORCID iD, goal and counts, and
SHALL be able to reassign a task and extend or release its lock. No one else SHALL see a
course's members or tasks.

#### Scenario: Student returns a task

- **WHEN** a member gives back an open task
- **THEN** the task is returned, its lock ends, and it no longer counts toward their goal

#### Scenario: Another user reads a course

- **WHEN** a signed-in user who is neither the course's teacher nor an admin requests the
  course's member list
- **THEN** the request is refused with 403

### Requirement: Lock status on the record page without naming anyone

The record page SHALL show when a record holds a live lock and until when, SHALL disable the
contribution form for users the lock excludes, and SHALL NOT name the assignee. Lock status
SHALL be served by an endpoint that is never publicly cached.

#### Scenario: Visitor sees a locked record

- **WHEN** anyone opens a record holding a live lock
- **THEN** the page says it is assigned to a course until the end date, with no student named

#### Scenario: The assignee opens their own record

- **WHEN** the assigned student opens the record
- **THEN** the page shows the lock date and leaves their contribution form enabled
