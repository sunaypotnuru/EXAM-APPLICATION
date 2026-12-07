"""Every offered language: stdin->stdout round trip, runtime error exit code, and
(for compiled languages) a compile error with diagnostics. Skipped only when a
toolchain is not installed in the current environment (the Docker image has all)."""

import pytest

from conftest import auth, student_login


@pytest.fixture(scope="module")
def stu(client, fac):
    """Own slot + student so this module cannot disturb the other suites' shared state."""
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "LANGTEST01",
            "full_name": "Lang Tester",
            "year": "3rd Year",
            "password": "pw-test",
        },
    )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-LANG-ALL",
            "exam_title": "Language matrix",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. T",
            "target_year": "3rd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 60,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 50,
            "rolls": ["LANGTEST01"],
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert (
        client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code
        == 200
    )
    h = auth(
        student_login(
            client, slot["exam_lab_id"], "LANGTEST01", "pw-test", entry="enter-1"
        )
    )
    assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"
    return h


CASES = {
    "python": (
        "t.py",
        "n=int(input())\nprint(n*3)\n",
        "def f(:\n",
        "raise SystemExit(3)\n",
    ),
    "c": (
        "t.c",
        '#include <stdio.h>\nint main(){int n;scanf("%d",&n);printf("%d\\n",n*3);return 0;}\n',
        "int main(){ return x; }\n",
        "int main(){ return 3; }\n",
    ),
    "cpp": (
        "t.cpp",
        "#include <iostream>\nint main(){int n;std::cin>>n;std::cout<<n*3<<std::endl;}\n",
        "int main(){ return x; }\n",
        "int main(){ return 3; }\n",
    ),
    "java": (
        "Main.java",
        "import java.util.*;\npublic class Main{public static void main(String[] a){Scanner s=new Scanner(System.in);System.out.println(s.nextInt()*3);}}\n",
        "public class Main{ void f( }\n",
        "public class Main{public static void main(String[] a){System.exit(3);}}\n",
    ),
    "javascript": (
        "t.js",
        "const n=Number(require('fs').readFileSync(0,'utf8').trim());console.log(n*3);\n",
        None,
        "process.exit(3);\n",
    ),
    "typescript": (
        "t.ts",
        "const n: number = Number(require('fs').readFileSync(0,'utf8').trim());\nconsole.log(n*3);\n",
        "const x: number = 'a';\n",
        "process.exit(3);\n",
    ),
    "go": (
        "t.go",
        'package main\nimport "fmt"\nfunc main(){var n int; fmt.Scan(&n); fmt.Println(n*3)}\n',
        "package main\nfunc main(){ x }\n",
        'package main\nimport "os"\nfunc main(){ os.Exit(3) }\n',
    ),
    "rust": (
        "t.rs",
        'use std::io::*;\nfn main(){let mut s=String::new();stdin().read_line(&mut s).unwrap();let n:i32=s.trim().parse().unwrap();println!("{}",n*3);}\n',
        'fn main(){ let x: i32 = "a"; }\n',
        "fn main(){ std::process::exit(3); }\n",
    ),
    "php": (
        "t.php",
        '<?php $n=intval(trim(fgets(STDIN)));echo $n*3,"\\n";\n',
        None,
        "<?php exit(3);\n",
    ),
    "ruby": ("t.rb", "n=gets.to_i\nputs n*3\n", None, "exit 3\n"),
    "r": (
        "t.R",
        'con <- file("stdin"); n <- as.integer(readLines(con, n=1)); cat(n*3, "\\n")\n',
        None,
        "quit(status=3)\n",
    ),
    "bash": ("t.sh", "read n\necho $((n*3))\n", None, "exit 3\n"),
}


def _run(client, stu, name, code, stdin="14\n"):
    client.put(
        "/api/student/files",
        headers=stu,
        json={"files": [{"file_path": name, "file_content": code}]},
    )
    return client.post(
        "/api/student/run", headers=stu, json={"entry_file": name, "stdin": stdin}
    ).json()


@pytest.mark.parametrize("lang", sorted(CASES))
def test_language_roundtrip(client, stu, lang):
    import polyglot_sandbox as sb
    import json

    if not sb.LANGUAGES[lang]["bin"]:
        pytest.skip(f"{lang} toolchain not installed here")
    name, good, bad, fail = CASES[lang]
    r = _run(client, stu, name, good)
    if lang in ("c", "cpp", "go", "rust"):
        print(f"\n[DEBUG {lang}] Full response: {json.dumps(r, indent=2)}")
        assert (
            r["exit_code"] == 0 and "42" in r["stdout"]
        ), f"stderr: {r.get('stderr', 'N/A')}"
    else:
        assert r["exit_code"] == 0 and "42" in r["stdout"], (lang, r)
    r = _run(client, stu, name, fail)
    assert r["exit_code"] == 3, (lang, r)
    if bad:
        r = _run(client, stu, name, bad)
        assert r["exit_code"] != 0, (lang, r)
        assert r.get("is_compile_error") or r["stderr"], (lang, r)


def test_sql_dialects_declared(client):
    langs = {
        item["id"] for item in client.get("/api/public/languages").json()["languages"]
    }
    assert "sql" in langs
