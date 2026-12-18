"""Idempotent local-development seed for learning materials, mock tests, assessments,
practice problems, exam slots, and tasks across all 4 Elite Portal domains.

Preserves all existing user accounts and student domain enrollments.
Refuses to run when APP_ENV/FLASK_ENV is production or staging.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import is_production_environment  # noqa: E402


DOMAIN_CONTENT = {
    "DSA": {
        "days": [
            (
                "Arrays & Two Pointers",
                "Master array traversal, prefix sums, and the two-pointer technique.",
                "Understand O(n) scanning, sliding windows, and sorted pair-sum patterns.",
                [
                    ("Two Pointers & Sliding Window Walkthrough", "video", "18 min concept breakdown with dry runs", "https://www.youtube.com/watch?v=On03HWe2tZM", 18),
                    ("Arrays & Prefix Sum Reference Guide", "link", "Concise cheat sheet on array invariants and boundary checks", "https://cp-algorithms.com/data_structures/fenwick.html", None),
                    ("Pair Sum & Subarray Practice Set", "problem", "Curated warm-up problems before the mock quiz", "https://leetcode.com/problemset/", None),
                ],
            ),
            (
                "Hashing & Frequency Maps",
                "Solve lookup, grouping, and anagram problems in linear time.",
                "Design hash-key representations and avoid quadratic nested loops.",
                [
                    ("Hash Tables & Collision Handling", "video", "Understanding load factor and O(1) amortized lookup", "https://www.youtube.com/watch?v=shs0KM3wKv8", 22),
                    ("Python Dict & C++ unordered_map Notes", "link", "Complexity trade-offs and common pitfalls", "https://docs.python.org/3/library/collections.html", None),
                    ("Anagram & Subarray Zero-Sum Drills", "problem", "Practice problems using frequency counters", "https://leetcode.com/tag/hash-table/", None),
                ],
            ),
            (
                "Stacks, Queues & Monotonic Patterns",
                "Apply stacks and queues to next-greater-element and BFS problems.",
                "Recognize monotonic stack invariants and circular queue bounds.",
                [
                    ("Monotonic Stack Pattern Explained", "video", "Step-by-step derivation for Next Greater Element", "https://www.youtube.com/watch?v=Dq_PLkyHKww", 20),
                    ("Stack & Deque Standard Operations", "link", "Reference guide for O(1) push/pop/peek patterns", "https://en.cppreference.com/w/cpp/container/stack", None),
                    ("Parentheses & Stock Span Exercises", "problem", "Timed drills for stack mastery", "https://leetcode.com/tag/monotonic-stack/", None),
                ],
            ),
        ],
        "mcq": {
            "title": "DSA Mock Test 1: Complexity & Linear Structures",
            "description": "Timed mock test covering Big-O analysis, two pointers, hashing, and stacks.",
            "questions": [
                ("What is the time complexity of binary search on a sorted array of size n?", ["O(n)", "O(log n)", "O(n log n)", "O(1)"], 1),
                ("Which data structure enables finding Next Greater Element in O(n) time?", ["Min-Heap", "Monotonic Stack", "Linked List", "Trie"], 1),
                ("Average-case lookup time of a hash map with a good hash function is:", ["O(1)", "O(log n)", "O(n)", "O(n^2)"], 0),
                ("Two pointers works directly without extra sorting when the input array is:", ["Randomly shuffled", "Already sorted or monotonic", "Strictly prime numbers", "Empty"], 1),
            ],
        },
        "coding": {
            "title": "DSA Coding Assessment: Array Sum & Pair Check",
            "description": "Read N and N integers, and output their total sum.",
            "question_text": "Given an integer N on the first line and N space-separated integers on the second line, print the sum of all N integers.",
            "constraints": "1 <= N <= 10^5, -10^6 <= arr[i] <= 10^6",
            "sample_input": "4\n2 4 6 8",
            "sample_output": "20",
            "cases": [
                ("4\n2 4 6 8", "20", True),
                ("3\n-5 10 5", "10", True),
                ("1\n42", "42", False),
                ("5\n100 200 300 400 500", "1500", False),
            ],
        },
        "practice": [
            (
                "Sum of Array Elements",
                "Read N followed by N space-separated integers and print their sum.",
                "easy",
                "1 <= N <= 10^5",
                "5\n1 2 3 4 5",
                "15",
                [("5\n1 2 3 4 5", "15", True), ("3\n10 -3 7", "14", True), ("1\n0", "0", False)],
            ),
            (
                "Maximum Element in List",
                "Read N followed by N integers and print the largest integer.",
                "medium",
                "1 <= N <= 10^5, values fit in 32-bit signed int",
                "4\n3 9 2 7",
                "9",
                [("4\n3 9 2 7", "9", True), ("3\n-10 -3 -20", "-3", True), ("5\n100 4 99 100 1", "100", False)],
            ),
            (
                "Count Even Numbers",
                "Read N followed by N integers and print how many of them are even.",
                "hard",
                "1 <= N <= 10^5",
                "6\n1 2 3 4 5 6",
                "3",
                [("6\n1 2 3 4 5 6", "3", True), ("4\n1 3 5 7", "0", True), ("5\n0 2 -4 7 8", "4", False)],
            ),
        ],
        "task": ("Daily DSA Drill: 2 Array Problems", "Solve two array/two-pointer problems and submit a link or screenshot."),
    },
    "FULLSTACK": {
        "days": [
            (
                "HTTP, REST APIs & Status Codes",
                "Understand request/response lifecycles, HTTP verbs, and RESTful resource design.",
                "Choose proper status codes (200, 201, 400, 401, 403, 404) and idempotent methods.",
                [
                    ("HTTP & REST API Fundamentals", "video", "Methods, headers, cookies, and status codes in practice", "https://www.youtube.com/watch?v=-MTSQjw5DrM", 16),
                    ("MDN HTTP Status Codes Reference", "link", "Complete guide to 2xx, 4xx, and 5xx responses", "https://developer.mozilla.org/en-US/docs/Web/HTTP/Status", None),
                    ("API Endpoint Design Checklist", "problem", "Review pagination, validation, and error envelopes", "https://fastapi.tiangolo.com/tutorial/", None),
                ],
            ),
            (
                "React State, Hooks & TypeScript",
                "Build type-safe React components with clean state and effect lifecycles.",
                "Manage controlled forms, memoized derivations, and effect cleanups.",
                [
                    ("React Hooks & Data Fetching Patterns", "video", "Preventing stale closures and race conditions", "https://www.youtube.com/watch?v=TNhaISOUy6Q", 24),
                    ("React Official Docs: Synchronizing with Effects", "link", "When to use useEffect and how to clean up subscriptions", "https://react.dev/learn/synchronizing-with-effects", None),
                    ("TypeScript + React Cheatsheet", "problem", "Typing props, events, and API responses cleanly", "https://react-typescript-cheatsheet.netlify.app/", None),
                ],
            ),
            (
                "Relational Modeling & Auth Sessions",
                "Design normalized SQL schemas, indexes, and cookie/token authentication.",
                "Protect mutations with CSRF tokens and role-based access dependencies.",
                [
                    ("SQL Indexing & Joins Deep Dive", "video", "B-tree indexes, foreign keys, and avoiding N+1 queries", "https://www.youtube.com/watch?v=HubezEEEQG8", 21),
                    ("OWASP Session Management Cheat Sheet", "link", "HttpOnly, SameSite, and CSRF defense principles", "https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html", None),
                    ("SQLAlchemy 2.0 ORM Queries", "problem", "Practice joins and unique constraints safely", "https://docs.sqlalchemy.org/en/20/", None),
                ],
            ),
        ],
        "mcq": {
            "title": "Full Stack Mock Test 1: Web, React & REST",
            "description": "Assess your understanding of HTTP semantics, React hooks, and web security.",
            "questions": [
                ("Which HTTP status code is most appropriate when a resource is newly created via POST?", ["200 OK", "201 Created", "204 No Content", "409 Conflict"], 1),
                ("Which cookie flag prevents client-side JavaScript from reading the session cookie via document.cookie?", ["Secure", "HttpOnly", "Max-Age", "Path"], 1),
                ("In React, returning a function from useEffect is used to:", ["Trigger an immediate re-render", "Clean up timers, listeners, or subscriptions on unmount/re-run", "Cache state in localStorage", "Bypass TypeScript checks"], 1),
                ("Which HTTP method is idempotent by specification?", ["POST", "PUT", "CONNECT", "PATCH (always non-idempotent)"], 1),
            ],
        },
        "coding": {
            "title": "Full Stack Coding Assessment: Query String Parser",
            "description": "Parse key=value pairs from a query string and print sorted output.",
            "question_text": "Given a single line containing a URL query string without '?' (e.g. 'b=2&a=1&c=3'), print each 'key: value' pair on its own line sorted alphabetically by key.",
            "constraints": "1 <= pairs <= 50, keys are unique alphanumeric strings",
            "sample_input": "role=student&batch=2029&active=true",
            "sample_output": "active: true\nbatch: 2029\nrole: student",
            "cases": [
                ("role=student&batch=2029&active=true", "active: true\nbatch: 2029\nrole: student", True),
                ("z=9&a=1", "a: 1\nz: 9", True),
                ("page=2&limit=20&sort=asc", "limit: 20\npage: 2\nsort: asc", False),
            ],
        },
        "practice": [
            (
                "Normalize Email Address",
                "Read an email string, trim surrounding whitespace, convert to lowercase, and print it.",
                "easy",
                "Length <= 200",
                "  Student.Name@College.EDU  ",
                "student.name@college.edu",
                [("  Student.Name@College.EDU  ", "student.name@college.edu", True), ("ADMIN@ELITE.EDU", "admin@elite.edu", True), ("user@test.com", "user@test.com", False)],
            ),
            (
                "Slugify Page Title",
                "Read a title string, lowercase it, strip leading/trailing spaces, and replace spaces with hyphens '-'.",
                "medium",
                "Single line input",
                "Full Stack Web Portal",
                "full-stack-web-portal",
                [("Full Stack Web Portal", "full-stack-web-portal", True), ("React Hooks Guide", "react-hooks-guide", True), ("API v1", "api-v1", False)],
            ),
            (
                "Count HTTP 2xx Responses",
                "Read N followed by N HTTP status codes and print how many are in the 200..299 success range.",
                "hard",
                "1 <= N <= 10^4",
                "5\n200 201 404 500 204",
                "3",
                [("5\n200 201 404 500 204", "3", True), ("3\n401 403 503", "0", True), ("4\n200 202 299 301", "3", False)],
            ),
        ],
        "task": ("Daily Full Stack Task: REST API Notes", "Document 5 REST endpoints with request/response payloads and submit your link or PDF."),
    },
    "AIML": {
        "days": [
            (
                "Python NumPy & Data Preprocessing",
                "Clean datasets, handle missing values, and vectorize numerical operations.",
                "Use vectorized operations, train/test splits, and feature scaling properly.",
                [
                    ("NumPy & Pandas Foundations", "video", "Vectorization, broadcasting, and DataFrame transformations", "https://www.youtube.com/watch?v=QUT1VHiLmmI", 25),
                    ("Scikit-Learn Preprocessing Guide", "link", "StandardScaler, OneHotEncoder, and preventing data leakage", "https://scikit-learn.org/stable/modules/preprocessing.html", None),
                    ("Feature Engineering Exercises", "problem", "Clean and normalize tabular sample datasets", "https://www.kaggle.com/learn/pandas", None),
                ],
            ),
            (
                "Supervised Learning & Evaluation Metrics",
                "Train regression and classification models and evaluate precision, recall, and F1.",
                "Choose metrics aligned with class imbalance and interpret confusion matrices.",
                [
                    ("Precision, Recall, F1 & ROC-AUC Explained", "video", "Evaluating classifiers beyond raw accuracy", "https://www.youtube.com/watch?v=4jRBRDbJemM", 19),
                    ("Scikit-Learn Model Evaluation Docs", "link", "Confusion matrix, cross-validation, and F1-score formulas", "https://scikit-learn.org/stable/modules/model_evaluation.html", None),
                    ("Bias-Variance Tradeoff Lab", "problem", "Diagnose overfitting vs underfitting via learning curves", "https://www.kaggle.com/learn/intro-to-machine-learning", None),
                ],
            ),
            (
                "Neural Networks & Gradient Descent",
                "Understand activations, backpropagation, and loss optimization.",
                "Compare SGD, Adam, learning rates, and regularization techniques.",
                [
                    ("Neural Networks & Backpropagation Intuition", "video", "Visualizing weights, ReLU, and gradient flow", "https://www.youtube.com/watch?v=aircAruvnKk", 19),
                    ("PyTorch Autograd & Optimization Basics", "link", "Understanding loss.backward() and optimizer.step()", "https://pytorch.org/tutorials/beginner/basics/intro.html", None),
                    ("Activation Function Comparison", "problem", "Compare Sigmoid, Tanh, and ReLU gradients", "https://playground.tensorflow.org/", None),
                ],
            ),
        ],
        "mcq": {
            "title": "AI/ML Mock Test 1: Fundamentals & Evaluation",
            "description": "Mock quiz covering preprocessing, overfitting, metrics, and gradient descent.",
            "questions": [
                ("Which metric is most informative when evaluating a classifier on a heavily imbalanced dataset (e.g. 1% positive)?", ["Raw Accuracy", "F1-Score / Precision-Recall AUC", "R-squared", "Training Loss only"], 1),
                ("Fitting a StandardScaler on the full dataset BEFORE splitting into train and test causes:", ["Faster convergence", "Data leakage", "Higher variance regularization", "Underfitting"], 1),
                ("A model with 99% training accuracy and 62% validation accuracy is exhibiting:", ["Underfitting", "Overfitting", "Zero bias and zero variance", "Perfect generalization"], 1),
                ("Which activation function helps mitigate vanishing gradients in deep hidden layers?", ["Step function", "ReLU", "Linear identity", "Constant zero"], 1),
            ],
        },
        "coding": {
            "title": "AI/ML Coding Assessment: ReLU Activation",
            "description": "Apply the ReLU activation max(0, x) to a sequence of integers.",
            "question_text": "Given N followed by N space-separated integers, apply ReLU(x) = max(0, x) to each integer and print the resulting values separated by spaces.",
            "constraints": "1 <= N <= 10^4",
            "sample_input": "5\n-3 0 4 -1 9",
            "sample_output": "0 0 4 0 9",
            "cases": [
                ("5\n-3 0 4 -1 9", "0 0 4 0 9", True),
                ("3\n-5 -2 -1", "0 0 0", True),
                ("4\n10 20 -30 40", "10 20 0 40", False),
            ],
        },
        "practice": [
            (
                "Dot Product of Two Vectors",
                "Read N, then N integers for vector A, then N integers for vector B. Print their dot product.",
                "easy",
                "1 <= N <= 10^4",
                "3\n1 2 3\n4 5 6",
                "32",
                [("3\n1 2 3\n4 5 6", "32", True), ("2\n-1 5\n3 2", "7", True), ("4\n0 0 0 0\n9 8 7 6", "0", False)],
            ),
            (
                "Argmax Index Finder",
                "Read N followed by N integers representing class scores, and print the 0-based index of the highest score (first index on tie).",
                "medium",
                "1 <= N <= 10^4",
                "4\n10 45 20 45",
                "1",
                [("4\n10 45 20 45", "1", True), ("3\n-5 -2 -9", "1", True), ("5\n99 1 2 3 4", "0", False)],
            ),
            (
                "Classification Accuracy Percentage",
                "Read N, then N ground-truth labels (0/1), then N predicted labels (0/1). Print integer accuracy percentage rounded down (floor(correct * 100 / N)).",
                "hard",
                "1 <= N <= 10^4",
                "4\n1 0 1 1\n1 0 0 1",
                "75",
                [("4\n1 0 1 1\n1 0 0 1", "75", True), ("3\n1 1 1\n1 1 1", "100", True), ("5\n0 1 0 1 0\n1 0 1 0 1", "0", False)],
            ),
        ],
        "task": ("Daily AI/ML Task: Confusion Matrix Analysis", "Compute precision, recall, and F1 for a sample binary classifier and submit your notes."),
    },
    "EMBEDDED": {
        "days": [
            (
                "Microcontroller GPIO & Bit Manipulation",
                "Control digital I/O registers using bitwise AND, OR, XOR, and bit shifts.",
                "Set, clear, toggle, and read individual register bits safely in C.",
                [
                    ("Bitwise Operations for Embedded C", "video", "Register masks, bit-shifting, and volatile keyword", "https://www.youtube.com/watch?v=xQ628u0rS4Q", 20),
                    ("Embedded C Bit Manipulation Guide", "link", "Standard macros for setting, clearing, and testing bits", "https://en.wikipedia.org/wiki/Bit_manipulation", None),
                    ("GPIO Register Exercises", "problem", "Practice bitmask calculations for 8-bit and 32-bit ports", "https://embeddedartistry.com/blog/", None),
                ],
            ),
            (
                "Timers, PWM & Interrupts (ISR)",
                "Generate PWM duty cycles and write safe Interrupt Service Routines.",
                "Keep ISRs short, use volatile shared flags, and compute timer reload ticks.",
                [
                    ("Interrupts & Timers Explained", "video", "Hardware interrupts, NVIC priorities, and PWM frequency", "https://www.youtube.com/watch?v=uKwD3y_lT5E", 22),
                    ("Using volatile in Embedded C", "link", "Why compiler optimization breaks non-volatile ISR flags", "https://barrgroup.com/embedded-systems/how-to/c-volatile-keyword", None),
                    ("PWM Duty Cycle Calculations", "problem", "Compute timer CCR values for target motor speeds", "https://www.arduino.cc/en/Tutorial/Foundations/PWM", None),
                ],
            ),
            (
                "UART, SPI, I2C & IoT Telemetry",
                "Compare serial bus protocols and frame sensor packets reliably.",
                "Distinguish baud rate, clock lines, addressing, and MQTT payloads.",
                [
                    ("UART vs SPI vs I2C Protocols", "video", "Wiring, speeds, pull-up resistors, and full-duplex vs half-duplex", "https://www.youtube.com/watch?v=IyGwvG42U7E", 18),
                    ("I2C & SPI Bus Specification Summary", "link", "Start/stop conditions, ACK/NACK, and chip-select lines", "https://learn.sparkfun.com/tutorials/i2c", None),
                    ("IoT Sensor Frame Parsing", "problem", "Extract temperature/humidity values from telemetry strings", "https://mqtt.org/", None),
                ],
            ),
        ],
        "mcq": {
            "title": "Embedded & IoT Mock Test 1: Registers, Protocols & RTOS",
            "description": "Mock quiz on bitwise masks, volatile ISRs, UART/I2C/SPI, and PWM.",
            "questions": [
                ("Why must a global variable modified inside an Interrupt Service Routine (ISR) be declared 'volatile'?", ["To store it in flash memory", "To prevent the compiler from caching it in a register and skipping memory reads", "To make it thread-safe automatically", "To double its bit width"], 1),
                ("Which serial communication protocol uses SDA and SCL lines with 7-bit or 10-bit slave addressing?", ["UART", "I2C", "SPI", "CAN"], 1),
                ("Which C expression sets bit 3 (0-indexed) of an 8-bit register REG without modifying other bits?", ["REG &= ~(1 << 3)", "REG |= (1 << 3)", "REG ^= (1 << 3)", "REG = (1 << 3)"], 1),
                ("In a 100 Hz PWM signal with a 25% duty cycle, how long is the signal HIGH each period?", ["2.5 ms", "25 ms", "0.25 ms", "10 ms"], 0),
            ],
        },
        "coding": {
            "title": "Embedded Coding Assessment: Set Bits Counter",
            "description": "Count active HIGH pins in an 8-bit/32-bit GPIO port register.",
            "question_text": "Given a non-negative integer representing a GPIO port register value, print the number of bits set to 1 (population count).",
            "constraints": "0 <= reg <= 2^31 - 1",
            "sample_input": "13",
            "sample_output": "3",
            "cases": [
                ("13", "3", True),
                ("0", "0", True),
                ("255", "8", False),
                ("1024", "1", False),
            ],
        },
        "practice": [
            (
                "Check Power of Two",
                "Read a positive integer N and print YES if it is a power of 2 (single bit set), otherwise NO.",
                "easy",
                "1 <= N <= 10^9",
                "16",
                "YES",
                [("16", "YES", True), ("12", "NO", True), ("1", "YES", False)],
            ),
            (
                "Set Specific Register Bit",
                "Read two integers: REG (current 0..255 register value) and K (bit index 0..7). Print the new register value after setting bit K to 1.",
                "medium",
                "0 <= REG <= 255, 0 <= K <= 7",
                "8 1",
                "10",
                [("8 1", "10", True), ("5 0", "5", True), ("0 7", "128", False)],
            ),
            (
                "Parity Bit Calculator",
                "Read an integer N (0..255). Print 1 if N has an odd number of 1-bits, or 0 if it has an even number of 1-bits.",
                "hard",
                "0 <= N <= 255",
                "7",
                "1",
                [("7", "1", True), ("3", "0", True), ("0", "0", False)],
            ),
        ],
        "task": ("Daily Embedded Task: GPIO & Protocol Summary", "Write a quick comparison of UART, SPI, and I2C pinouts and submit your PDF or link."),
    },
}


def main():
    if is_production_environment():
        print("Refusing to seed demo domain content in production/staging.")
        sys.exit(1)

    from app import create_app, db, seed_admin_user, seed_domains
    from app.models import (
        Announcement,
        Assessment,
        AssessmentOption,
        AssessmentQuestion,
        Domain,
        DomainAssignment,
        EliteTask,
        ExamSlot,
        LearningDay,
        LearningMaterial,
        PracticeQuestion,
        PracticeTestCase,
        TestCase,
        User,
    )

    app = create_app()
    with app.app_context():
        seed_admin_user()
        seed_domains()
        db.session.commit()

        admin = User.query.filter_by(role="admin").first()
        coordinator = User.query.filter_by(email="assessment@elite.edu").first() or admin
        author_id = coordinator.id
        admin_id = admin.id
        now = datetime.utcnow()

        stats = {"days": 0, "materials": 0, "assessments": 0, "practice": 0, "slots": 0, "tasks": 0}

        for code, spec in DOMAIN_CONTENT.items():
            domain = Domain.query.filter_by(code=code).first()
            if domain is None:
                continue

            if coordinator and coordinator.role == "coordinator":
                if not DomainAssignment.query.filter_by(
                    user_id=coordinator.id, domain_id=domain.id, assignment_type="coordinator"
                ).first():
                    db.session.add(
                        DomainAssignment(
                            user_id=coordinator.id,
                            domain_id=domain.id,
                            assignment_type="coordinator",
                            is_primary=(code == "DSA"),
                        )
                    )

            # 1. Learning Days & Materials
            first_day = None
            for idx, (day_title, day_desc, day_obj, materials) in enumerate(spec["days"], start=1):
                day = LearningDay.query.filter_by(domain_id=domain.id, day_number=idx).first()
                if day is None:
                    day = LearningDay(
                        domain_id=domain.id,
                        day_number=idx,
                        title=day_title,
                        description=day_desc,
                        learning_objectives=day_obj,
                        status="published",
                        published_at=now - timedelta(days=4 - idx),
                        created_by=author_id,
                    )
                    db.session.add(day)
                    db.session.flush()
                    stats["days"] += 1
                if idx == 1:
                    first_day = day

                if day.materials.count() == 0:
                    for m_idx, (m_title, m_type, m_desc, m_url, m_dur) in enumerate(materials, start=1):
                        db.session.add(
                            LearningMaterial(
                                learning_day_id=day.id,
                                title=m_title,
                                material_type=m_type,
                                description=m_desc,
                                url=m_url,
                                duration_minutes=m_dur,
                                display_order=m_idx,
                                status="published",
                                created_by=author_id,
                            )
                        )
                        stats["materials"] += 1

            # 2. MCQ Mock Test Assessment
            mcq_spec = spec["mcq"]
            mcq_assessment = Assessment.query.filter_by(domain_id=domain.id, title=mcq_spec["title"]).first()
            if mcq_assessment is None:
                mcq_assessment = Assessment(
                    domain_id=domain.id,
                    learning_day_id=first_day.id if first_day else None,
                    title=mcq_spec["title"],
                    description=mcq_spec["description"],
                    assessment_type="mcq",
                    grading_mode="automatic",
                    attendance_points=5,
                    total_marks=len(mcq_spec["questions"]) * 5,
                    time_limit_minutes=20,
                    max_attempts=3,
                    show_results_after="submission",
                    show_correct_answers=True,
                    status="published",
                    published_at=now - timedelta(hours=2),
                    instructions="Answer all multiple-choice questions. Results and answer explanations are shown immediately after submission.",
                    created_by=author_id,
                )
                db.session.add(mcq_assessment)
                db.session.flush()
                stats["assessments"] += 1

                for q_idx, (q_text, opts, correct_idx) in enumerate(mcq_spec["questions"], start=1):
                    q = AssessmentQuestion(
                        assessment_id=mcq_assessment.id,
                        question_type="mcq",
                        question_text=q_text,
                        marks=5,
                        display_order=q_idx,
                    )
                    db.session.add(q)
                    db.session.flush()
                    for o_idx, opt_text in enumerate(opts):
                        db.session.add(
                            AssessmentOption(
                                question_id=q.id,
                                option_text=opt_text,
                                is_correct=(o_idx == correct_idx),
                                display_order=o_idx + 1,
                            )
                        )

            # 3. Coding Assessment
            code_spec = spec["coding"]
            code_assessment = Assessment.query.filter_by(domain_id=domain.id, title=code_spec["title"]).first()
            if code_assessment is None:
                code_assessment = Assessment(
                    domain_id=domain.id,
                    learning_day_id=first_day.id if first_day else None,
                    title=code_spec["title"],
                    description=code_spec["description"],
                    assessment_type="coding",
                    grading_mode="automatic",
                    attendance_points=5,
                    allowed_languages=["python", "c", "cpp", "java", "javascript"],
                    total_marks=20,
                    time_limit_minutes=45,
                    max_attempts=2,
                    show_results_after="submission",
                    show_correct_answers=True,
                    status="published",
                    published_at=now - timedelta(hours=2),
                    instructions="Write a program reading from stdin and printing to stdout. Test with sample cases before submitting.",
                    created_by=author_id,
                )
                db.session.add(code_assessment)
                db.session.flush()
                stats["assessments"] += 1

                cq = AssessmentQuestion(
                    assessment_id=code_assessment.id,
                    question_type="coding",
                    question_text=code_spec["question_text"],
                    marks=20,
                    display_order=1,
                    constraints=code_spec["constraints"],
                    sample_input=code_spec["sample_input"],
                    sample_output=code_spec["sample_output"],
                )
                db.session.add(cq)
                db.session.flush()
                pts_each = 20 // len(code_spec["cases"])
                for c_idx, (inp, exp, is_sample) in enumerate(code_spec["cases"], start=1):
                    db.session.add(
                        TestCase(
                            question_id=cq.id,
                            input_data=inp,
                            expected_output=exp,
                            points=pts_each,
                            is_sample=is_sample,
                            display_order=c_idx,
                        )
                    )

            # 4. Practice Questions (ungraded coding mock problems)
            for p_idx, (p_title, p_prompt, p_diff, p_cons, p_sin, p_sout, p_cases) in enumerate(spec["practice"], start=1):
                pq = PracticeQuestion.query.filter_by(domain_id=domain.id, title=p_title).first()
                if pq is None:
                    pq = PracticeQuestion(
                        domain_id=domain.id,
                        title=p_title,
                        prompt=p_prompt,
                        difficulty=p_diff,
                        marks=10 if p_diff == "easy" else (15 if p_diff == "medium" else 20),
                        constraints=p_cons,
                        sample_input=p_sin,
                        sample_output=p_sout,
                        starter_code={},
                        allowed_languages=["python", "c", "cpp", "java", "javascript"],
                        status="published",
                        display_order=p_idx,
                        created_by=author_id,
                    )
                    db.session.add(pq)
                    db.session.flush()
                    stats["practice"] += 1
                    for tc_idx, (inp, exp, is_sample) in enumerate(p_cases, start=1):
                        db.session.add(
                            PracticeTestCase(
                                question_id=pq.id,
                                input_data=inp,
                                expected_output=exp,
                                is_sample=is_sample,
                                display_order=tc_idx,
                            )
                        )

            # 5. Open Exam Slot for booking
            if ExamSlot.query.filter_by(domain_id=domain.id, assessment_id=mcq_assessment.id, status="open").first() is None:
                db.session.add(
                    ExamSlot(
                        domain_id=domain.id,
                        assessment_id=mcq_assessment.id,
                        starts_at=now + timedelta(hours=2),
                        ends_at=now + timedelta(hours=6),
                        capacity=50,
                        status="open",
                        created_by=author_id,
                    )
                )
                stats["slots"] += 1

            # 6. Active Daily Elite Task
            t_title, t_desc = spec["task"]
            if EliteTask.query.filter_by(domain_id=domain.id, title=t_title).first() is None:
                db.session.add(
                    EliteTask(
                        title=t_title,
                        description=t_desc,
                        instructions="Submit a link, PDF, or screenshot before 11:59 PM IST to build your streak.",
                        domain_id=domain.id,
                        category="general",
                        potential_points=50,
                        allowed_evidence_formats=["pdf", "image", "zip", "link"],
                        status="active",
                        due_date=now + timedelta(days=7),
                        publish_at=now - timedelta(hours=12),
                        created_by=admin_id,
                    )
                )
                stats["tasks"] += 1

        # 7. Announcements
        notices = [
            ("Learning Materials & Mock Tests Live", "Learning days, MCQ mock tests, coding assessments, and practice questions are now published across all 4 domains.", "academic", "all"),
            ("Complete Your Domain Selection", "DSA is compulsory. Select up to 2 optional domains under My Domain to unlock full materials and tests.", "general", "students"),
        ]
        for title, content, cat, aud in notices:
            if Announcement.query.filter_by(title=title).first() is None:
                db.session.add(
                    Announcement(
                        title=title,
                        content=content,
                        category=cat,
                        target_audience=aud,
                        status="published",
                        publish_at=now - timedelta(hours=6),
                        created_by=admin_id,
                    )
                )

        db.session.commit()
        print("Multi-domain content seed complete:", stats)


if __name__ == "__main__":
    main()
