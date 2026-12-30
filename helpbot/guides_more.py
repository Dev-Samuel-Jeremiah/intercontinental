"""
More of Ask Me's how-to library: the features added since the first guides were written (report PDFs, the
month register, automatic head's remarks…) and the everyday jobs in each module. Same format as guides.py.
"""
from .guides import ACCOUNTS, ADMIN, EXAMS, QA_OFFICE, Guide

HOSTEL = 'the boarding house master or the school administrator'
LIBRARY = 'the librarian'
TRANSPORT = 'the transport manager or the school administrator'
WELFARE = 'the school nurse, the welfare team or the school administrator'
STORE = 'the store keeper or the school administrator'

MORE = [
    # ─── Results: new ─────────────────────────────────────────────────────────
    Guide('report_pdfs', 'Upload a learner’s PDF report (progress report) for parents', ['results:report_pdfs'],
          ask=['upload report pdf', 'upload progress report', 'send report to parents', 'pdf report for parents',
               'early years report', 'upload pdf result', 'send pdf report', 'report pdfs'],
          who=('teacher', 'form_teacher', 'admin', 'leader'), owner=EXAMS,
          steps=['Open [[results:report_pdfs]].', 'Choose the **Class** and the **Term**.',
                 'To upload many at once, drop the PDFs in the box (or tap it to choose them). Each file goes to the '
                 'learner whose full name is in the file name, e.g. “Fatima_Abdul_Malik_Sani_Progress_Report.pdf”.',
                 'For one learner, click **Upload** on their row and choose the PDF.',
                 'Reports stay **Not sent** until you click **Send** on a row or **Send all unsent** (or tick **Send to '
                 'the families now** before you click **Upload**).',
                 'The family is told, and sees the report beside **View results** on their dashboard.'],
          tips=['Sending is optional: a report you do not send is never shown to the family.',
                'Click **Unsend** to hide a sent report again, **Replace** to upload a new copy, or the bin to remove it.',
                'Only real PDFs up to 10 MB each are accepted. Files whose name does not match a learner are listed, '
                'so you can upload them on the right row.',
                'Teachers see their own classes; administrators see every class.'],
          then=['print_report_cards']),
    Guide('detailed_score_sheet', 'Enter scores on the Conventional College score sheet (ass_1 … exCBT)',
          ['results:manual_score_entry'],
          ask=['ass_1', 'midcbt', 'excbt', 'midtm', 'conventional college scores', 'score sheet 230',
               'print blank score sheet', 'cumulative score sheet', 'student score sheet', 'cont ass'],
          who=('teacher', 'form_teacher', 'admin', 'leader'), owner=EXAMS,
          steps=['Open [[results:manual_score_entry]] and choose the **Class**, **Subject** and **Term**.',
                 'In a Conventional College class, each learner has a box for every part: ass_1–ass_5, note, midTm, '
                 'midCBT, ass_6–ass_10, exam and exCBT. Leave a box empty if the learner has no mark for it yet.',
                 'The gold columns (Cont Ass, MidTm, Exam) and the total are worked out as you type. Click **Save All '
                 'Scores**.',
                 'Click **Print blank sheet** for the paper sheet to fill by hand, or **Print with scores**.'],
          tips=['Cont Ass = (ass_1–ass_10) ÷ 100 × 10; MidTm = (note + midTm + midCBT) ÷ 60 × 20; Exam = exam + exCBT.',
                'A learner with no exam or exCBT typed shows **ABS** under Exam on the report sheet.',
                'The Excel sheet (**Download sheet**) has the same columns.',
                'Each learner’s cumulative score sheet (every subject, with total and average) and the cumulative report '
                'sheets print from **Batch Results** or **Term Results** for the class.']),
    Guide('score_import', 'Import scores from the old software (cumulative score sheets)', ['results:score_import'],
          ask=['import scores', 'import results', 'old software', 'move scores', 'upload score sheet pdf',
               'bring scores over', 'cumulative score sheet import', 'migrate results'],
          who=('admin', 'leader'), owner=EXAMS,
          steps=['Set the section up first: Sections → Conventional College → Results & settings → Marking → '
                 '**Use the Conventional College set-up**.',
                 'Open [[results:score_import]], choose the **Class** and **Term**, and choose the class’s '
                 'cumulative score-sheet PDF from the old software (a page per learner). Click **Read and preview**.',
                 'Check the preview: each sheet’s learner (exact, names in another order, or a close spelling to '
                 'confirm), each subject, and any **Marks to look at** — a subject whose marks do not add up to the '
                 'total printed on the sheet.',
                 'Change any match with the drop-downs (**Check again** to see the result), then click **Import the '
                 'scores**.'],
          tips=['Nothing is saved until you click Import. Importing again after a correction replaces the same '
                'learners’ scores.',
                'Afterwards print the class’s **Score sheets** and **Report sheets** from the same page.',
                'Learners in the class but not in the file keep their scores.']),
    Guide('section_conventional_setup', 'Set up a section with the Conventional College score and report sheets',
          ['platform_school:campuses'],
          ask=['conventional college setup', 'cumulative report sheet', 'set up conventional college',
               'section score sheet parts', 'detailed score sheet setup'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[platform_school:campuses]] and click **Results & settings →** beside the section.',
                 'On the **Marking** tab, click **Use the Conventional College set-up**: it sets the 15-part score sheet, '
                 'the A1–F9 grading and the cumulative report sheet for that section only.',
                 'On **Profile**, type the lines under the name on the report sheet (website, phone numbers, motto, '
                 'address) and set **The head signs as** to Principal.',
                 'To change the parts later, edit **Detailed score sheet** on the Marking tab; saved scores are '
                 'worked out again.'],
          tips=['Other sections keep their own marking and report card.']),
    Guide('next_term_fees', 'Publish next term’s fees so parents can see them early', ['finance:manage_fees'],
          ask=['next term fees', 'next term fee', 'fee structure for next term', 'publish fees early',
               'new intake fees', 'returning students fees', 'fee analysis', 'fees for new intakes'],
          who=('admin', 'account', 'leader'), owner=ACCOUNTS,
          steps=['Make sure next term exists under Academic Terms, with its start date.',
                 'Open [[finance:manage_fees]]. Type the fee name and amount, and choose next term under **Term** '
                 '(it is marked “next term”).',
                 'Choose the **Class** or **Section**, and under **Who pays it** choose **Returning learners only**, '
                 '**New intakes only** or **Every learner** — e.g. ₦630,000 for returning pupils and ₦855,000 for '
                 'new intakes.',
                 'List **What it covers** (one per line) and, if you like, attach the fee analysis PDF. Click **Add Fee**.'],
          tips=['Parents see it under **Next term’s fees** on their Fees page and dashboard, and may pay early. It is not '
                'owed — on bills, the Fee Desk or reminders — until that term begins.',
                'New intakes are learners in their first term; everyone else is returning.']),
    Guide('parent_next_term_fees', 'See next term’s fees for my child', ['finance:parent_wallet'],
          ask=['next term fees', 'how much is next term', 'fees for next term', 'pay next term early'],
          who=('parent',), owner=ACCOUNTS,
          steps=['Open [[finance:parent_wallet]] and choose your child.',
                 'Scroll to **Next term’s fees**: each fee, what it covers and the total. Click **Fee analysis** for '
                 'the school’s PDF.',
                 'To pay early, fund your wallet and click **Pay early**.'],
          tips=['They are not owed until next term begins.']),
    Guide('skills_behaviour', 'Tick skills and behaviour and write remarks on Term Results', ['results:term_results'],
          ask=['skills and behaviour', 'affective domain', 'psychomotor', 'tick behaviour', 'rate behaviour',
               'subject remark', 'subject teacher comment', 'term results remark', 'skills rating'],
          who=('teacher', 'form_teacher', 'admin', 'leader'), owner=EXAMS,
          steps=['Open [[results:term_results]].',
                 'Choose the **Class**, then the **Student** (the report sheet opens at once) and check the **Term**.',
                 'The bar at the top shows whose report you are working on. Under **Skills & Behaviour Assessment**, '
                 'tick a rating from 1 to 5 for each skill; it saves by itself and shows **Saved**.',
                 'To take a rating off, tick the same box again.',
                 'Type each subject’s remark and the class teacher’s remark; they save as you type.',
                 'Click **Next learner** to move to the next child in the class.'],
          tips=['If the bar says **Not saved**, check your internet; it tries again by itself.',
                'Teachers only see the classes they teach or are form teacher of.'],
          then=['class_remarks', 'print_report_cards']),
    Guide('head_remarks', 'Head of school’s remark on report cards', ['results:term_results', 'results:batch_results'],
          ask=['head teacher remark', 'head of school remark', 'principal comment', 'head remark', 'principal remark',
               'automatic remark', 'head comment on result'],
          who=('admin', 'leader'), owner=EXAMS,
          steps=['You do not have to write them one by one: when a report card has no head’s remark, the portal '
                 'writes the school’s comment for the learner’s average: 80–100 “An excellent result. Keep it up.”, '
                 '70–79 “A very good result. Keep it up.”, 60–69 “A good result. You can do better.”, 50–59 '
                 '“A fair result. Try harder.”, below 50 “Below average. Please sit up.”',
                 'To write or change one yourself, open [[results:term_results]], choose the class and the student, '
                 'and type in **Head of School’s Remark**. It saves as you type and replaces the automatic one.'],
          tips=['A remark the head has written is never changed by the portal.']),

    # ─── Parents ──────────────────────────────────────────────────────────────
    Guide('parent_report_pdf', 'Open my child’s PDF report from the teacher', ['results:dashboard'],
          ask=['progress report pdf', 'download report', 'teacher report pdf', 'early years report',
               'download progress report', 'report from teacher'],
          who=('parent',), owner='the school office',
          steps=['On your dashboard, click the **Progress report** button beside **View results** — or open '
                 '[[results:dashboard]].',
                 'Under your child, click **View** to read it, or **Download** to save the PDF.'],
          tips=['You only see a report once the teacher has sent it. You get a notification when it arrives.'],
          then=['parent_results']),

    # ─── Staff attendance ─────────────────────────────────────────────────────
    Guide('staff_attendance_month', 'See staff attendance for a whole month', ['safety:staff_attendance'],
          ask=['staff attendance for the month', 'monthly staff attendance', 'filter staff attendance by month',
               'staff attendance november', 'who was absent this month', 'staff lateness this month'],
          who=('admin', 'leader', 'account'), owner=ADMIN,
          steps=['Open [[safety:staff_attendance]] and click **Month** at the top (next to **Day**).',
                 'Use the arrows or the month box to choose the month.',
                 '**Summary** shows each person’s working days, on time, late, absent, leave, minutes late, hours on '
                 'site, punctuality and attendance. **Daily register** shows every day: P on time, L late, A absent, '
                 'Lv leave, V weekend visit.',
                 'Search a name, use **Has absences**, **Has lates** or **Perfect**, or sort the list.',
                 'Click **Excel** or **PDF register** to download that month.'],
          then=['download_staff_attendance', 'staff_hours']),
    Guide('staff_clock_log', 'See staff clock-in scans, faces and phones', ['idcards:staff_attendance_log'],
          ask=['staff clock log', 'clock in log', 'staff faces', 'registered phones', 'who scanned in'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[idcards:staff_attendance_log]].',
                 'See every clock-in and clock-out, each member of staff’s registered face (their first selfie) and the '
                 'phones registered for “own phone only”.',
                 'Click **Download attendance** for a file, or **Reception QR** to print the clock-in code.']),

    # ─── Teachers: everyday ──────────────────────────────────────────────────
    Guide('my_todo', 'Keep my own to-do list', ['teaching:tasks'],
          ask=['my tasks', 'to do list', 'add a task for myself', 'reminder for myself'],
          who=('teacher', 'staff'), owner=ADMIN,
          steps=['Open [[teaching:tasks]].', 'Type the task and click **Add**. Tasks the school gives you appear here too.']),
    Guide('duty_roster', 'See my duties and make the duty rota', ['teaching:duties'],
          ask=['duty roster', 'my duty', 'gate duty', 'break duty', 'make duty rota'],
          who=('teacher', 'staff', 'admin'), owner=ADMIN,
          steps=['Open [[teaching:duties]]. **My duties** shows yours; **Coming up** shows everyone’s.',
                 'Administrators: add the duty posts with **Add post**, then click **Fill school days** to share them '
                 'fairly (staff on approved leave are skipped).'],
          tips=['Everyone on duty is emailed the evening before. Download the rota as **CSV** or **Excel**.']),
    Guide('handover_notes', 'Leave a handover note for a colleague', ['teaching:handovers'],
          ask=['handover', 'going on leave handover', 'pass on my class', 'handover note'],
          who=('teacher', 'staff'), owner=ADMIN,
          steps=['Open [[teaching:handovers]].', 'Under **New handover**, choose the colleague and write what they need '
                 'to know, then click **Send handover**.', '**For me** lists the handovers left for you.']),
    Guide('teacher_appointments', 'Set the times parents can book with me', ['family:staff_appointments',
                                                                             'timetable:my_meetings'],
          ask=['parent appointment times', 'when parents can meet me', 'my parent meetings', 'meeting slots'],
          who=('teacher', 'staff'), owner=ADMIN,
          steps=['Open [[family:staff_appointments]].', 'Under **Add meeting times**, choose the day and times and click '
                 '**Add**. Booked times disappear from what parents see.',
                 'See who booked under **Coming up** — and for parent–teacher evenings, open [[timetable:my_meetings]].']),
    Guide('staff_handbook', 'Read the staff handbook', ['hr:handbook'],
          ask=['staff handbook', 'school rules for staff', 'staff policies'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[hr:handbook]] to read the school’s rules and policies.',
                 'Administrators can click **Upload handbook** to put up a new copy.']),
    Guide('calendar_sync', 'Put my timetable on my phone’s calendar', ['timetable:calendar_sync'],
          ask=['timetable on my phone', 'google calendar', 'calendar sync', 'add timetable to calendar'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[timetable:calendar_sync]].',
                 'Click **Open in my calendar app** (or **Copy** the link and add it in Google, Apple or Outlook calendar).',
                 'Your lessons, parent meetings, bookings and school events appear and update by themselves.'],
          tips=['Shared the link by mistake? Click **Make a new link** — the old one stops working.']),
    Guide('teaching_resources', 'Share and find teaching resources', ['teaching:resources'],
          ask=['teaching resources', 'share worksheet', 'upload slides', 'past questions for teachers'],
          who=('teacher',), owner=ADMIN,
          steps=['Open [[teaching:resources]].', 'Search with **Find**, or fill in **Add a resource** (file or link) and '
                 'click **Add**.']),
    Guide('name_picker', 'Pick a student at random, time an activity or make groups', ['teaching:picker'],
          ask=['name picker', 'random student', 'pick a student', 'class timer', 'make groups'],
          who=('teacher',), owner=ADMIN,
          steps=['Open [[teaching:picker]] and choose the class.',
                 'Click **Pick a name** (no repeats until **Start again**), **Make groups**, or start a 1, 3 or 5 minute '
                 'timer.']),
    Guide('syllabus_coverage', 'Check syllabus coverage against the scheme of work', ['curriculum:home'],
          ask=['syllabus coverage', 'scheme of work coverage', 'topics covered', 'am i behind on the scheme'],
          who=('teacher', 'hod', 'qa', 'admin', 'leader'), owner=QA_OFFICE,
          steps=['Open [[curriculum:home]].', 'Each class and subject shows the topics taught against what the scheme '
                 'says should be done by now. Click **Open** for the detail or **Write a lesson note**.']),
    Guide('my_work_reports', 'Write my daily or weekly work report', ['hr:my_reports'],
          ask=['work report', 'daily report', 'weekly report', 'staff report', 'write my report'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[hr:my_reports]].', 'Click **Write today’s report** (or **Write this week’s report**), write '
                 'what you did and submit it. Drafts stay private until you submit.'],
          tips=['Daily reports count as on time until the end of the next day; weekly ones until the Monday after.']),
    Guide('review_work_reports', 'Review staff work reports', ['hr:staff_reports'],
          ask=['review staff reports', 'staff daily reports', 'who did not submit report'],
          who=('admin', 'leader', 'hod'), owner=ADMIN,
          steps=['Open [[hr:staff_reports]].', 'Use **To review**, **Late** or **Outstanding** to find reports, open one '
                 'and give feedback. **Print** prints the register.']),
    Guide('reply_to_query', 'Reply to a query issued to me', ['hr:queries'],
          ask=['query', 'i was queried', 'reply to query', 'answer a query', 'query letter', 'respond to query'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[hr:queries]] (the badge shows a query waiting for you) and click **Read & reply**.',
                 'Write your explanation and/or upload your signed reply letter (PDF, Word or photo), then click '
                 '**Send my reply**. You are notified when it is accepted or rejected.'],
          tips=['A reply cannot be edited once sent. If more explanation is asked for, the query opens again for you.']),
    Guide('issue_query', 'Issue a query to a member of staff and review the reply', ['hr:queries'],
          ask=['issue query', 'query a teacher', 'query a staff', 'query letter to staff', 'review query reply'],
          who=('admin', 'leader', 'hod', 'qa'), owner=ADMIN,
          steps=['Open [[hr:queries]] and click **Issue a query**. Choose the staff member, the nature of the query, the subject, the facts '
                 'and the date to reply by, and click **Issue the query**.',
                 'When they reply, open it from [[hr:queries]] (Issued by me) and **Accept**, **Reject** (with the '
                 'action taken), **Ask for more** or **Withdraw**.'],
          tips=['A query can only go to staff below you: heads of department query teachers, the heads of the school '
                'query heads of department, administrators query anyone.']),
    Guide('assigned_tasks', 'Report on a task the school gave me', ['taskdesk:mine'],
          ask=['assigned tasks', 'task from the principal', 'task given to me', 'report on a task'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[taskdesk:mine]].', 'Open the task, write your report and send it. The feedback appears here.']),
    Guide('task_desk', 'Give tasks to staff and review them', ['taskdesk:desk'],
          ask=['give task to staff', 'assign task', 'task desk', 'delegate work'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[taskdesk:desk]].', 'Under **Give a task**, choose a person or a group (e.g. **All teachers**), '
                 'write the task and the due date, then click **Give the task**.',
                 'Open a task to read the reports and give feedback and a rating.']),

    # ─── Learning Vault ──────────────────────────────────────────────────────
    Guide('vault_add', 'Add a video or teaching material to the Learning Vault', ['vault:home'],
          ask=['learning vault', 'upload video', 'educational video', 'instructional materials', 'add material',
               'upload lesson video', 'teaching video', 'video archive', 'upload notes for a class', 'youtube link'],
          who=('qa', 'admin', 'leader', 'teacher'), owner=QA_OFFICE,
          steps=['Open [[vault:home]] and click **Add material** (or click it on a class or subject page, to fill that in).',
                 'Choose **Upload a file** (a video, PDF, Word, PowerPoint, audio or picture) or **Paste a link** '
                 '(YouTube, Vimeo, Google Drive or a website).',
                 'Give it a **Title**, choose the **Subject**, and optionally the **Term** and **Topic**.',
                 'Tick every **Class** it is for. **Tick all** ticks every arm of a year group at once.',
                 'Click **Add to the Learning Vault**. A bar shows the upload; keep the page open until it finishes.'],
          tips=['Videos can be up to 500 MB; MP4 plays on every phone and computer. For a longer video, put it on '
                'YouTube and paste the link: it plays inside the Learning Vault.',
                'The teachers of the ticked classes see the material at once.',
                'Open a material and click **Edit** to change it or move it to other classes, or **Remove** to '
                'delete it for every class.',
                'Teachers add materials for the classes they teach (the subjects they teach there) and their form '
                'class, and change only what they added. The office adds for every class.',
                'Everyone views materials in the page; only the school administrator can download them.'],
          then=['vault_open']),
    Guide('vault_open', 'Watch the videos and materials for my classes (Learning Vault)', ['vault:home'],
          ask=['learning vault', 'watch video', 'lesson videos', 'materials for my class', 'educational videos',
               'instructional materials', 'teaching materials', 'video for my subject'],
          who=('teacher', 'staff', 'admin'), owner=QA_OFFICE,
          steps=['Open [[vault:home]]. Your classes are listed (the office and the heads see every class).',
                 'Click a class to see its subjects, then a subject to see its videos and materials by term and topic.',
                 'Click a material to watch it or read it in the page. Only the school administrator can download '
                 'materials.'],
          tips=['Use **Search** at the top to find a material by title, topic or subject.',
                'A class appears here once the office has given you a subject in it (Subject Allocation) or made you '
                'its form teacher.']),

    # ─── CBT and exams ───────────────────────────────────────────────────────
    Guide('question_bank', 'Add questions to the question bank', ['cbt:bank'],
          ask=['question bank', 'add question', 'save questions', 'write questions with ai', 'release questions to students'],
          who=('teacher', 'admin'), owner=EXAMS,
          steps=['Open [[cbt:bank]].', 'Click **Add a question** (or **Write questions with AI**), fill it in and click '
                 '**Save to the bank**.',
                 'Use **Filter** to find questions; tick some and click **Add to exam**, or **Release to students** for '
                 'practice in the Quiz Centre.']),
    Guide('exam_analysis', 'See CBT exam scores and analysis', ['cbt:exam_results', 'cbt:mastery_class'],
          ask=['exam analysis', 'cbt results', 'exam scores analysis', 'topic mastery', 'topics to reteach'],
          who=('teacher', 'admin', 'leader'), owner=EXAMS,
          steps=['Open [[cbt:exam_results]], filter by exam or class, and **Export** or **Print** the results.',
                 'Open [[cbt:mastery_class]] to see each topic in green, amber or red, and **Topics to reteach**.']),
    Guide('exam_timetable', 'Build the exam timetable and seating', ['cbt:timetables', 'cbt:halls'],
          ask=['exam timetable', 'build exam timetable', 'exam halls', 'seating plan'],
          who=('admin',), owner=EXAMS,
          steps=['Add the halls first in [[cbt:halls]] (**Add hall**, with the seat layout).',
                 'Open [[cbt:timetables]], choose the classes and dates and click **Build timetable**. No class ever '
                 'sits two papers at once.']),
    Guide('session_results', 'See a student’s cumulative session results', ['results:cumulative_results'],
          ask=['session results', 'cumulative result', 'third term cumulative', 'annual result'],
          who=('admin', 'leader'), owner=EXAMS,
          steps=['Open [[results:cumulative_results]].', 'Choose the **Session**, **Class** and **Student**, then click **View**.']),

    # ─── Attendance (students) ────────────────────────────────────────────────
    Guide('late_arrivals', 'See which children arrived late', ['users:lateness'],
          ask=['late arrivals', 'students who came late', 'lateness report'],
          who=('admin', 'leader', 'form_teacher'), owner=ADMIN,
          steps=['Open [[users:lateness]] to see the month’s late arrivals. **Print** prints the list.']),
    Guide('absence_reasons', 'Accept a parent’s reason for an absence', ['users:absence_reasons'],
          ask=['absence reason', 'excuse absence', 'parent explained absence', 'excused absence'],
          who=('admin', 'form_teacher'), owner=ADMIN,
          steps=['Open [[users:absence_reasons]].', 'Under **Waiting for review**, accept a reason to count the absence '
                 'as excused.', 'To record one yourself, fill in **Record a reason** and click **Record (excused)**.']),
    Guide('attendance_follow_up', 'Follow up children with poor attendance', ['users:attendance_follow_up',
                                                                              'users:attendance_heatmap'],
          ask=['follow up absent students', 'poor attendance', 'attendance heatmap', 'children often absent'],
          who=('admin', 'leader', 'form_teacher'), owner=ADMIN,
          steps=['Open [[users:attendance_follow_up]] for children below 90% or absent 3+ days running without a '
                 'reason (**Thresholds** changes the limits).',
                 'Open [[users:attendance_heatmap]] to see every school day at a glance.']),

    # ─── Calendar, cover, rooms ──────────────────────────────────────────────
    Guide('school_calendar', 'Add events and holidays to the school calendar', ['curriculum:calendar',
                                                                                'academics:manage_public_holidays'],
          ask=['school calendar', 'add event', 'add holiday', 'public holidays', 'pta meeting date', 'mid term break'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[curriculum:calendar]] and fill in **Add an event**, then click **Add to calendar**. Parents '
                 'see everything not marked staff-only.',
                 'Click **Fill in Nigerian holidays** for the year, or add one with **Add holiday** '
                 '(also in [[academics:manage_public_holidays]]).']),
    Guide('cover_teachers', 'Arrange cover for absent teachers', ['curriculum:cover'],
          ask=['cover for absent teacher', 'substitute teacher', 'teacher absent who covers', 'cover lessons'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[curriculum:cover]]. Teachers on approved leave are listed already; **Add** anyone else who is away.',
                 'Choose a cover teacher for each lesson — free teachers of the subject are suggested first.']),
    Guide('free_periods', 'Find a time when several teachers are free', ['timetable:free_finder'],
          ask=['free periods', 'when are teachers free', 'find a meeting time', 'free period finder'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[timetable:free_finder]], pick the teachers (and a room if needed) and click **Find free '
                 'periods**. Green periods suit everyone.']),
    Guide('room_booking', 'Book the hall, a lab or the computer room', ['timetable:room_bookings'],
          ask=['book a room', 'book the hall', 'book computer lab', 'room booking'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[timetable:room_bookings]].', 'Choose the room, day and period and book it. Lessons and other '
                 'bookings are checked first.']),
    Guide('after_school_lessons', 'Set up after-school lessons and their fees', ['timetable:extras'],
          ask=['after school lessons', 'extra lessons', 'coaching classes', 'lesson fees'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[timetable:extras]].', 'Under **New group**, set the subject, weekly time, room, teacher and fee, '
                 'then click **Create group** and add the learners.'],
          tips=['These fees are billed separately: paid from the family wallet, at the bursary, or waived.']),

    # ─── Academic setup ──────────────────────────────────────────────────────
    Guide('departments', 'Set up departments and heads of department', ['curriculum:departments'],
          ask=['departments', 'head of department', 'create department', 'hod'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[curriculum:departments]].', 'Under **New department**, give it a name, choose the head and its '
                 'subjects, then click **Create department**. Use **Edit** to change one.']),
    Guide('student_subjects', 'Choose which subjects a student offers', ['users:student_subject_manager',
                                                                         'curriculum:streams'],
          ask=['student offering subject', 'not offering', 'student subjects', 'electives', 'streams science arts'],
          who=('admin',), owner=ADMIN,
          steps=['For one student, open [[users:student_subject_manager]], find the student and mark each subject '
                 'offering or not offering. Results update at once.',
                 'For senior classes, set up the streams in [[curriculum:streams]] (**Create stream**) and choose each '
                 'class’s streams there.']),
    Guide('passport_photos', 'Upload many passport photos at once', ['users:bulk_photos'],
          ask=['passport photos', 'upload student photos', 'bulk photos', 'student pictures'],
          who=('admin',), owner=ADMIN,
          steps=['Name each photo with the student’s admission number (e.g. ICS-2024-015.jpg).',
                 'Open [[users:bulk_photos]], choose the photos and click **Upload and match**.']),
    Guide('certificates_alumni', 'Print graduation certificates and see the alumni', ['curriculum:graduation_certificates',
                                                                                      'users:alumni_register'],
          ask=['graduation certificate', 'print certificates', 'alumni', 'graduates list'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[curriculum:graduation_certificates]] to print one certificate per graduate (A4 landscape).',
                 'Open [[users:alumni_register]] for every graduate and where they went; **Download list** saves it.']),
    Guide('houses', 'Run sports houses and award points', ['users:houses'],
          ask=['sports houses', 'house points', 'award house points', 'put students in houses'],
          who=('admin', 'teacher'), owner=ADMIN,
          steps=['Open [[users:houses]].', 'Create the houses, then click **Share students into houses evenly**.',
                 'Under **Award points**, choose the house and points and click **Award**.']),
    Guide('clubs', 'Run clubs and societies', ['curriculum:clubs'],
          ask=['clubs', 'societies', 'create club', 'club members'],
          who=('admin', 'teacher'), owner=ADMIN,
          steps=['Open [[curriculum:clubs]].', 'Under **New club**, fill in the name and patron and click **Create club**; '
                 'then add members, officers and meetings.']),

    # ─── HR ──────────────────────────────────────────────────────────────────
    Guide('import_staff', 'Import staff from Excel', ['users:import_staff'],
          ask=['import staff', 'upload staff excel', 'add many staff'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[users:import_staff]] and click **Download template**.', 'Fill in one row per member of staff.',
                 'Choose the file and click **Check the file**. Every row is checked before anything is saved.']),
    Guide('hr_records', 'Keep staff HR records', ['hr:people', 'hr:directory'],
          ask=['hr records', 'staff file', 'staff contract', 'staff directory', 'staff phone number'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[hr:people]] and click **Open file** on a member of staff for onboarding, contracts, training, '
                 'discipline and exit.',
                 'For phone numbers and roles, open [[hr:directory]].']),
    Guide('appraisals', 'Run staff appraisals', ['hr:appraisals'],
          ask=['staff appraisal', 'appraise teachers', 'appraisal cycle', 'self appraisal'],
          who=('staff', 'admin'), owner=ADMIN,
          steps=['Administrators: open [[hr:appraisals]] and click **Start cycle**.',
                 'Each member of staff scores themselves under **My appraisals** (1 poor to 5 excellent); the head of '
                 'department or an administrator then reviews it.'],
          then=['teacher_kpis']),
    Guide('recruitment', 'Post a job vacancy', ['hr:vacancies'],
          ask=['recruitment', 'post a job', 'vacancy', 'job applications'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[hr:vacancies]].', 'Fill in **New vacancy** and click **Publish**. It appears on the school’s '
                 'public careers page and the applications come back here.']),

    # ─── Boarding ────────────────────────────────────────────────────────────
    Guide('exeats', 'Handle exeats (boarders going home)', ['hostel:exeats'],
          ask=['exeat', 'boarder going home', 'sign out boarder', 'exeat approval'],
          who=('staff', 'admin'), owner=HOSTEL,
          steps=['Open [[hostel:exeats]].', 'Approve the requests under **Waiting for you**; the gate signs children out '
                 'and back in.', 'To arrange one yourself, fill in **Arrange an exeat** and click **Send to the parent**.'],
          tips=['Families get an email (and SMS) at each step.']),
    Guide('assign_bed', 'Give a boarder a bed', ['hostel:assign_bed', 'hostel:bed_map'],
          ask=['assign bed', 'hostel bed', 'allocate room', 'bed space'],
          who=('staff', 'admin'), owner=HOSTEL,
          steps=['Open [[hostel:assign_bed]], choose the student and a free bed, then click **Assign Bed**.',
                 'See every bed in [[hostel:bed_map]].']),

    # ─── Library ─────────────────────────────────────────────────────────────
    Guide('library_desk', 'Lend and take back library books', ['library:desk'],
          ask=['lend a book', 'borrow book', 'return book', 'library desk', 'issue book'],
          who=('lib', 'admin'), owner=LIBRARY,
          steps=['Open [[library:desk]].', 'Scan the borrower’s ID card (or type an admission number or staff '
                 'username), then scan each book’s barcode.',
                 'To take a book back, scan it under **Return a book** and click **Return**.']),
    Guide('library_catalogue', 'Add books to the library catalogue', ['library:catalogue', 'library:loans'],
          ask=['add book to library', 'catalogue', 'isbn', 'overdue books', 'lost book'],
          who=('lib', 'admin'), owner=LIBRARY,
          steps=['Open [[library:catalogue]]. Type the ISBN and click **Look up** to fill in the details, then **Add**.',
                 'Open [[library:loans]] for **Overdue** books (borrowers are reminded) and to mark a book lost.']),
    Guide('find_book', 'Find and reserve a library book', ['library:search', 'library:mine'],
          ask=['find a book', 'library book', 'reserve a book', 'is the book available', 'my library loans'],
          who=('all',), owner=LIBRARY,
          steps=['Open [[library:mine]] and click **Find a book**.',
                 'Open [[library:search]].',
                 'Type the title or author and click **Search**. If every copy is out, reserve it — you are told when '
                 'it is ready.'],
          tips=['[[library:mine]] also shows the books you have borrowed and when they are due back.']),

    # ─── Transport ───────────────────────────────────────────────────────────
    Guide('bus_routes', 'Set up bus routes and riders', ['transport:home'],
          ask=['bus routes', 'school bus', 'add bus route', 'bus stops'],
          who=('admin', 'staff'), owner=TRANSPORT,
          steps=['Open [[transport:home]] and click **Add route** under **New route**.',
                 'Add the stops and the children who ride it. Parents see the bus on their portal.']),
    Guide('bus_trip', 'Run today’s bus trip (drivers and attendants)', ['transport:my_trips'],
          ask=['start bus trip', 'driver trip', 'scan children on bus', 'bus attendant'],
          who=('staff',), owner=TRANSPORT,
          steps=['Open [[transport:my_trips]] on your phone and open the trip.',
                 'Keep the page open while driving so parents can see the bus, and scan each child on and off.']),

    # ─── Facilities and stores ───────────────────────────────────────────────
    Guide('report_fault', 'Report a fault (fan, tap, socket…)', ['facilities:maintenance'],
          ask=['report a fault', 'broken fan', 'repair', 'maintenance request', 'something is broken'],
          who=('staff',), owner=STORE,
          steps=['Open [[facilities:maintenance]].', 'Fill in **Report a fault** and click **Report**. You are emailed '
                 'when it is fixed.']),
    Guide('requisition', 'Ask for items from the store (requisition)', ['facilities:requisitions'],
          ask=['requisition', 'request items', 'need chalk', 'ask for supplies', 'store request'],
          who=('staff',), owner=STORE,
          steps=['Open [[facilities:requisitions]].', 'Fill in **Ask for items** and click **Send for approval**. You are '
                 'emailed when it is decided.']),
    Guide('inventory_issue', 'Add stock and issue items', ['inventory:stock_in', 'inventory:issue_asset'],
          ask=['add stock', 'issue item', 'inventory', 'stock in'],
          who=('staff', 'admin'), owner=STORE,
          steps=['New stock: open [[inventory:stock_in]], fill in the details and click **Confirm**.',
                 'To give an item to a member of staff or a place, open [[inventory:issue_asset]] and click **Issue Asset**.']),

    # ─── Finance ─────────────────────────────────────────────────────────────
    Guide('expenses', 'Record school spending (expenses)', ['finance:expenses', 'finance:petty_cash'],
          ask=['record expense', 'spending', 'money going out', 'petty cash', 'diesel expense'],
          who=('account', 'admin'), owner=ACCOUNTS,
          steps=['Open [[finance:expenses]], fill in **Record spending** with the receipt and click **Record expense**.',
                 'For small cash spending, use [[finance:petty_cash]] (**Record top-up** when the tin is refilled).']),
    Guide('payment_plans', 'Let a family pay fees in instalments', ['finance:payment_plans'],
          ask=['payment plan', 'instalment', 'pay in parts', 'installments'],
          who=('account', 'admin'), owner=ACCOUNTS,
          steps=['Open [[finance:payment_plans]].', 'Fill in **New plan** with the dates and amounts and click **Create plan**.',
                 'Click **Send reminders** to remind families before each date.']),
    Guide('discounts', 'Give discounts and scholarships', ['finance:discounts'],
          ask=['discount', 'scholarship', 'sibling discount', 'staff child discount', 'bursary award'],
          who=('account', 'admin'), owner=ACCOUNTS,
          steps=['Open [[finance:discounts]].', 'Fill in **Add a discount** and click **Add discount**. It comes off '
                 'automatically when a term’s bill is worked out.']),
    Guide('refunds', 'Refund a family', ['finance:refunds'],
          ask=['refund', 'overpaid fees', 'money back', 'return fees'],
          who=('account', 'admin'), owner=ACCOUNTS,
          steps=['Open [[finance:refunds]].', 'Fill in **Start a refund** and click **Request refund**. It is approved '
                 'and paid by different people.']),
    Guide('payroll_run', 'Run the payroll', ['payroll:runs'],
          ask=['payroll', 'pay salaries', 'salary run', 'prepare payroll'],
          who=('account', 'admin'), owner=ACCOUNTS,
          steps=['Open [[payroll:runs]] and click **Prepare run** for the month.',
                 'Check the pay, PAYE, pension and deductions, then send it for approval before payment.'],
          then=['download_staff_attendance']),
    Guide('shop_till', 'Sell from the shop or canteen till', ['finance:till'],
          ask=['shop till', 'canteen', 'sell items', 'school shop'],
          who=('account', 'staff'), owner=ACCOUNTS,
          steps=['Open [[finance:till]].', 'Tap the items into the basket, choose the student if paying from the family '
                 'wallet, and click **Charge**.']),

    # ─── Health, welfare, discipline ─────────────────────────────────────────
    Guide('sick_bay', 'Record a sick bay visit', ['welfare:sick_bay'],
          ask=['sick bay', 'child is sick', 'nurse visit', 'admit to sick bay'],
          who=('staff',), owner=WELFARE,
          steps=['Open [[welfare:sick_bay]].', 'Fill in **Admit** with the child and what is wrong and click **Admit**.',
                 'Discharge them when they go back to class, home or to hospital.'],
          tips=['The family gets an email and text when a child comes in, and again if they go home or to hospital.']),
    Guide('discipline_incident', 'Record a discipline incident', ['welfare:incidents'],
          ask=['discipline', 'incident', 'misbehaviour', 'fight', 'demerit'],
          who=('staff',), owner=WELFARE,
          steps=['Open [[welfare:incidents]].', 'Fill in **Record an incident** — what happened, how serious, what was '
                 'done — and click **Record**.'],
          tips=['Families are emailed unless you hide it from parents. Serious incidents alert the discipline team.']),
    Guide('accident_report', 'Report an accident or injury', ['welfare:accidents'],
          ask=['accident', 'injury', 'child got hurt', 'playground accident'],
          who=('staff',), owner=WELFARE,
          steps=['Open [[welfare:accidents]].', 'Fill in **Report an accident** and click **Send report**. The family is '
                 'emailed at once; the nurse follows up.']),

    # ─── Gate, visitors, pickup ──────────────────────────────────────────────
    Guide('visitors', 'Sign in visitors', ['safety:visitor_desk'],
          ask=['visitor', 'sign in visitor', 'visitor badge', 'expected visitor'],
          who=('staff', 'admin'), owner=ADMIN,
          steps=['Open [[safety:visitor_desk]].', 'For someone at the gate, click **Walk-in**; for someone coming later, '
                 '**Expect a visitor**.', 'Click **Check in & print badge** when they arrive.']),
    Guide('pickup_desk', 'Release a child at pickup', ['safety:pickup_desk'],
          ask=['pickup', 'release child', 'who is collecting', 'child pickup'],
          who=('staff', 'admin'), owner=ADMIN,
          steps=['Open [[safety:pickup_desk]].', 'Find the child, check who is collecting, and release them. The family '
                 'is told at once.']),
    Guide('gate_log', 'See who came in and out at the gate', ['idcards:gate_scan_log'],
          ask=['gate log', 'gate scans', 'who came in', 'student arrived'],
          who=('admin', 'staff'), owner=ADMIN,
          steps=['Open [[idcards:gate_scan_log]] to see every scan at the gate. **Reception QR** prints the code.']),
    Guide('lost_card', 'Switch off a lost ID card', ['safety:lost_cards'],
          ask=['lost id card', 'card missing', 'replace id card'],
          who=('admin', 'staff'), owner=ADMIN,
          steps=['Open [[safety:lost_cards]].', 'Fill in **Report a lost card** and click **Switch the card off** — it '
                 'stops working at the gate at once. A new card gets a fresh QR code.']),

    # ─── Communication ───────────────────────────────────────────────────────
    Guide('emergency_broadcast', 'Send an emergency message to everyone', ['communications:emergency'],
          ask=['emergency', 'school closure', 'security alert', 'early dismissal', 'urgent message to all parents'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[communications:emergency]].', 'Write the message and click **Send emergency broadcast**. It '
                 'goes by SMS and email to every parent and member of staff — even those who opted out.']),
    Guide('fee_reminders', 'Remind families who owe fees', ['communications:fee_reminders'],
          ask=['fee reminder', 'remind parents to pay', 'send fee reminders'],
          who=('account', 'admin'), owner=ACCOUNTS,
          steps=['Open [[communications:fee_reminders]] to see who owes, then click **Send Fee Reminders Now**.'],
          then=['debtors', 'fee_desk']),
    Guide('parent_chat_staff', 'Reply to parents’ chat messages', ['communications:chat'],
          ask=['parent chat', 'reply to parent', 'message from parent', 'chat with parents'],
          who=('teacher', 'staff', 'admin'), owner=ADMIN,
          steps=['Open [[communications:chat]].', 'Open a conversation and type your reply. You are only emailed about '
                 'new messages during office hours.']),
    Guide('consent_forms', 'Ask parents to sign a consent form', ['communications:consent_manage'],
          ask=['consent form', 'permission slip', 'excursion consent', 'trip permission'],
          who=('admin', 'leader', 'teacher'), owner=ADMIN,
          steps=['Open [[communications:consent_manage]].', 'Fill in **New consent form** and click **Create**. Parents '
                 'sign on the portal and you see who has replied.']),
    Guide('surveys', 'Run a survey or poll', ['communications:surveys'],
          ask=['survey', 'poll', 'questionnaire', 'ask parents opinion'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[communications:surveys]].', 'Fill in **New survey**, add the questions and click **Open survey**. '
                 'Results show as charts.']),
    Guide('complaints', 'Handle parents’ feedback and complaints', ['family:tickets'],
          ask=['complaint', 'parent feedback', 'ticket', 'parent complained'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[family:tickets]].', 'Use **Open** to see what needs an answer, open one and reply. The target '
                 'is resolved within 5 days.']),
    Guide('parent_corrections', 'Approve corrections parents send', ['users:change_requests'],
          ask=['correction from parent', 'parent changed details', 'wrong date of birth', 'record correction'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[users:change_requests]].', 'Under **Waiting**, approve or decline each one. Nothing changes until '
                 'you approve.']),
    Guide('ptm_sessions', 'Set up a parent–teacher meeting session', ['timetable:meetings'],
          ask=['parent teacher meeting', 'ptm', 'consultation day', 'open booking for parents'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[timetable:meetings]].', 'Fill in **New session** and click **Create and open booking**. Parents '
                 'book short slots with each of their child’s teachers.'],
          then=['teacher_appointments']),
    Guide('school_moments', 'Share photos and videos on School Moments', ['moments:home'],
          ask=['school moments', 'post photos', 'share pictures', 'upload class photos', 'post a video'],
          who=('teacher', 'staff', 'admin'), owner=ADMIN,
          steps=['Open [[moments:home]] and click **New post**.',
                 'Add the photos or videos, write a caption, choose who sees it (the whole school or a class) and post it.'],
          tips=['Administrators use **Review** to check posts and comments.']),
    Guide('school_blog', 'Write a post on the school blog', ['blog:feed'],
          ask=['school blog', 'news post', 'write blog', 'school news'],
          who=('admin', 'staff'), owner=ADMIN,
          steps=['Open [[blog:feed]] and click **New post** (or **Manage posts** to edit).']),

    # ─── Reports and AI ──────────────────────────────────────────────────────
    Guide('school_today', 'See the school at a glance and the board pack', ['analytics:home', 'analytics:board_pack'],
          ask=['school today', 'dashboard figures', 'board pack', 'report to the board', 'school statistics'],
          who=('admin', 'leader'), owner=ADMIN,
          steps=['Open [[analytics:home]] — click any number to see the students behind it; **Set targets** sets the '
                 'school’s targets.',
                 'Open [[analytics:board_pack]] for a printable report to the board (**Print / PDF**).']),
    Guide('ai_parent_message', 'Let the AI draft a message to a parent', ['assistant:new_message'],
          ask=['draft message to parent', 'ai message', 'write to a parent', 'help me write to parent'],
          who=('teacher', 'admin', 'staff'), owner=ADMIN,
          steps=['Open [[assistant:new_message]].', 'Write the facts in a few words and click **Write the draft**.',
                 'Check the draft and change anything before it is sent.']),
    Guide('early_warning', 'See students who may be slipping', ['assistant:at_risk'],
          ask=['early warning', 'at risk students', 'students slipping', 'struggling students'],
          who=('admin', 'leader', 'form_teacher'), owner=ADMIN,
          steps=['Open [[assistant:at_risk]]. Each student shows the reasons (attendance, last term’s results, fees).',
                 'Click **Next steps** for what to do.']),
    Guide('ai_questions', 'Let the AI write exam questions', ['assistant:questions'],
          ask=['ai questions', 'generate questions', 'question generator', 'write exam questions'],
          who=('teacher', 'admin'), owner=EXAMS,
          steps=['Open [[assistant:questions]], say what to write and click **Write questions**.',
                 'Check every question, fix or untick any, then add them to the question bank.'],
          then=['question_bank']),
    Guide('ask_me_answers', 'See what people ask Ask Me and add the school’s own answers', ['helpbot:insights'],
          ask=['ask me questions', 'what people ask', 'add answer to ask me', 'teach ask me', 'ask me not answered'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[helpbot:insights]] to see the most asked questions, what was **Not answered**, and who asked '
                 'for something their account cannot do.',
                 'Under **Add the school’s own answer**, write the question and the answer and click **Save answer**. '
                 'Ask Me uses it from then on.']),
    Guide('ask_the_school', 'Ask the school about term dates, fees and contacts', ['schoolai:ask'],
          ask=['when does school resume', 'term dates', 'school contact', 'ask the school'],
          who=('all',), owner='the school office',
          steps=['Open [[schoolai:ask]] and type your question, or tap one of the suggestions (e.g. **When does the term '
                 'resume?**).']),

    # ─── Settings and security ───────────────────────────────────────────────
    Guide('branding', 'Change the school’s colours and home page', ['platform_school:branding'],
          ask=['branding', 'school colours', 'change logo', 'website home page'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[platform_school:branding]].', 'Choose the colours and icon and click **Save**; change the website '
                 'home page and click **Save home page**.'],
          tips=['The logo, name and motto are set in School settings.']),
    Guide('two_step', 'Turn on two-step sign-in', ['security:me'],
          ask=['two step', '2fa', 'two factor', 'secure my account', 'signed in devices'],
          who=('staff',), owner=ADMIN,
          steps=['Open [[security:me]] and click **Set up two-step sign-in**, then follow the steps.',
                 'The same page shows where you are signed in now and lets you change your password.']),
    Guide('audit_trail', 'See the audit trail', ['security:audit'],
          ask=['audit trail', 'who changed', 'who deleted', 'activity log'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[security:audit]], use **Filter** to narrow it down, and **Download CSV** to keep a copy.']),
    Guide('data_backup', 'Back up or export the school’s data', ['platform_school:data'],
          ask=['backup', 'export data', 'download all data', 'back up now'],
          who=('admin',), owner=ADMIN,
          steps=['Open [[platform_school:data]].', 'Click **Back up now** for a backup, or **Prepare an export** to '
                 'download everything.'],
          tips=['A backup is also taken automatically every night, and the last 14 are kept.']),

    # ─── Students ────────────────────────────────────────────────────────────
    Guide('quiz_centre', 'Practise with quizzes in the Quiz Centre', ['cbt:practice'],
          ask=['quiz', 'practice questions', 'quiz centre', 'utme mock', 'practice test'],
          who=('student',), owner='your teacher',
          steps=['Open [[cbt:practice]].', 'Choose a subject, the difficulty and how many questions, then click **Start quiz** '
                 '(or **Take today’s**).', 'For a UTME-style mock, choose up to 4 subjects and click **Start the mock**.']),
    Guide('study_plan', 'Make my study plan', ['assistant:my_plan'],
          ask=['study plan', 'revision plan', 'what should i revise'],
          who=('student',), owner='your teacher',
          steps=['Open [[assistant:my_plan]] and click **Make my plan**. It uses your hardest topics, weaker subjects and '
                 'the exam timetable.']),
    Guide('my_practicals', 'See my practicals and their marks', ['labs:my'],
          ask=['my practicals', 'practical marks', 'lab work'],
          who=('student',), owner='your teacher',
          steps=['Open [[labs:my]] to see the practicals you have done, your attendance and marks.']),
]
