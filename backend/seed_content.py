"""
Default paper-set templates used when a new slot is created (faculty edit them
before launch) and for the demo slot. Starter files are skeletons — they never
contain the solution.
"""

GENERIC_SET_TEMPLATE = {
    "title": "Paper Set {L}",
    "description": (
        "Questions will be provided by your faculty in charge for this examination.\n\n"
        "Create your solution files using the '+' icon in the workspace sidebar according to the permitted languages."
    ),
    "files": [],
    "test_cases": [],
}

DEMO_SETS = {
    "SET_A": {
        "title": "Set A — SQL: Employee Database",
        "description": (
            "Q1 (10 marks). In employees.sql create a table EMPLOYEE(emp_id INT PRIMARY KEY, name VARCHAR(50), "
            "dept VARCHAR(20), salary DECIMAL(10,2)).\n"
            "Q2 (10 marks). Insert at least 5 employees across 3 departments.\n"
            "Q3 (10 marks). Write queries to list: (a) employees earning above the average salary, "
            "(b) department-wise total salary ordered by total descending.\n\n"
            "Click ▶ Run to execute the whole .sql file on your private MySQL database."
        ),
        "files": [
            {
                "file_path": "employees.sql",
                "file_content": (
                    "-- Set A: Employee database (your private MySQL schema)\n"
                    "-- Q1: CREATE TABLE EMPLOYEE (...);\n\n"
                    "-- Q2: INSERT INTO EMPLOYEE VALUES (...);\n\n"
                    "-- Q3 (a), (b):\n\n"
                    "SELECT 'ready' AS status;\n"
                ),
            }
        ],
        "test_cases": [],
    },
    "SET_B": {
        "title": "Set B — Python: Inventory Manager",
        "description": (
            "Q1 (15 marks). Read N lines of 'item quantity price' and print the total stock value "
            "rounded to 2 decimals as: Total: <value>\n"
            "Q2 (15 marks). Print the item with the highest stock value as: Max: <item>"
        ),
        "files": [
            {
                "file_path": "inventory.py",
                "file_content": (
                    "# Set B — Inventory manager\n"
                    "def main():\n"
                    "    n = int(input())\n"
                    "    items = []\n"
                    "    for _ in range(n):\n"
                    "        name, qty, price = input().split()\n"
                    "        items.append((name, int(qty), float(price)))\n"
                    "    # Student code: print Total and Max\n\n\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            }
        ],
        "test_cases": [
            {
                "id": "b1",
                "name": "Sample",
                "entry_file": "inventory.py",
                "stdin": "2\npen 10 2.5\nbook 3 40\n",
                "expected_output": "Total: 145.00\nMax: book\n",
                "match": "exact",
                "hidden": False,
                "marks": 15,
            },
            {
                "id": "b2",
                "name": "Hidden",
                "entry_file": "inventory.py",
                "stdin": "3\na 1 1\nb 2 2\nc 1 10\n",
                "expected_output": "Total: 15.00\nMax: c\n",
                "match": "exact",
                "hidden": True,
                "marks": 15,
            },
        ],
    },
    "SET_C": {
        "title": "Set C — C++: Matrix Operations",
        "description": (
            "Q1 (30 marks). Read an R x C matrix and print its transpose (space separated rows).\n"
            "Input: first line R C, then R lines of C integers."
        ),
        "files": [
            {
                "file_path": "matrix.cpp",
                "file_content": (
                    "// Set C — Matrix transpose\n"
                    "#include <bits/stdc++.h>\n"
                    "using namespace std;\n\n"
                    "int main() {\n"
                    "    int r, c;\n"
                    "    cin >> r >> c;\n"
                    "    // Student code: read the matrix and print its transpose\n"
                    "    return 0;\n"
                    "}\n"
                ),
            }
        ],
        "test_cases": [
            {
                "id": "c1",
                "name": "Sample 2x3",
                "entry_file": "matrix.cpp",
                "stdin": "2 3\n1 2 3\n4 5 6\n",
                "expected_output": "1 4\n2 5\n3 6\n",
                "match": "ignore_whitespace",
                "hidden": False,
                "marks": 15,
            },
            {
                "id": "c2",
                "name": "Hidden 1x1",
                "entry_file": "matrix.cpp",
                "stdin": "1 1\n7\n",
                "expected_output": "7\n",
                "match": "ignore_whitespace",
                "hidden": True,
                "marks": 15,
            },
        ],
    },
    "SET_D": {
        "title": "Set D — Java: Bank Account (OOP)",
        "description": (
            "Q1 (30 marks). Implement class Account with deposit/withdraw (reject overdraft). "
            "Read commands from input until END and print the final balance as: Balance: <amount>"
        ),
        "files": [
            {
                "file_path": "Main.java",
                "file_content": (
                    "// Set D — Bank account\n"
                    "import java.util.*;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) {\n"
                    "        Scanner sc = new Scanner(System.in);\n"
                    "        // Student code: process DEPOSIT x / WITHDRAW x commands until END\n"
                    "    }\n"
                    "}\n"
                ),
            }
        ],
        "test_cases": [
            {
                "id": "d1",
                "name": "Sample",
                "entry_file": "Main.java",
                "stdin": "DEPOSIT 100\nWITHDRAW 30\nWITHDRAW 500\nEND\n",
                "expected_output": "Balance: 70\n",
                "match": "exact",
                "hidden": False,
                "marks": 30,
            },
        ],
    },
}
