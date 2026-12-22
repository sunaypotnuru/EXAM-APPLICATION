"""Deep Learning (TensorFlow / Keras) and Scientific Visualization Test Suite.
Verifies that student machine learning and deep learning scripts compile, train,
evaluate, and generate headless Matplotlib/Seaborn plots cleanly inside the sandbox.
"""

import os
import pytest
from conftest import auth, student_login

try:
    import tensorflow as tf

    HAS_TF = True
except ImportError:
    HAS_TF = False


@pytest.fixture(scope="module")
def dl_student(client, fac):
    """Dedicated student & launched slot for Deep Learning and ML evaluation."""
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "DLSTUDENT01",
            "full_name": "DL Researcher",
            "year": "4th Year",
            "password": "pw-dl",
        },
    )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-DL-SUITE",
            "exam_title": "Deep Learning & Neural Networks",
            "subject_id": "sub-dl-01",
            "faculty_in_charge": "Dr. AI",
            "target_year": "4th Year",
            "entry_password": "enter-dl",
            "viva_password": "viva-dl",
            "finish_password": "finish-dl",
            "duration_mins": 90,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 50,
            "rolls": ["DLSTUDENT01"],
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
            client, slot["exam_lab_id"], "DLSTUDENT01", "pw-dl", entry="enter-dl"
        )
    )
    assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"
    return h


def test_tensorflow_neural_net_and_plot(client, dl_student, monkeypatch):
    """Run a real TensorFlow/Keras training loop that saves a training loss plot."""
    import os
    import polyglot_sandbox as ps

    if os.name == "nt":
        # Windows CPU-only TensorFlow + cold matplotlib font cache init takes ~28-35s
        monkeypatch.setattr(ps, "EXECUTION_TIMEOUT_SECONDS", 60.0)
    # Check if tensorflow is available in the current environment
    check_code = "import importlib.util; print('TF_OK' if importlib.util.find_spec('tensorflow') else 'NO_TF')"
    client.put(
        "/api/student/files",
        headers=dl_student,
        json={"files": [{"file_path": "check.py", "file_content": check_code}]},
    )
    chk = client.post(
        "/api/student/run", headers=dl_student, json={"entry_file": "check.py"}
    ).json()
    if "TF_OK" not in chk.get("stdout", ""):
        pytest.skip(
            "TensorFlow is not installed in the local host test environment (installed inside Docker)."
        )

    dl_script = """
import os
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "2"
os.environ["TF_ENABLE_ONEDNN_OPTS"] = "0"
import tensorflow as tf
import numpy as np
import matplotlib.pyplot as plt

np.random.seed(42)
tf.random.set_seed(42)

# Generate synthetic binary classification dataset
X = np.random.randn(80, 4).astype(np.float32)
y = (np.sum(X, axis=1) > 0).astype(np.float32).reshape(-1, 1)

# Build a compact MLP
model = tf.keras.Sequential([
    tf.keras.layers.Input(shape=(4,)),
    tf.keras.layers.Dense(8, activation="relu"),
    tf.keras.layers.Dense(1, activation="sigmoid"),
])

model.compile(optimizer="adam", loss="binary_crossentropy", metrics=["accuracy"])
history = model.fit(X, y, epochs=6, batch_size=16, verbose=0)
loss = history.history["loss"]
print(f"MLP_TRAINED: loss_start={loss[0]:.4f} loss_final={loss[-1]:.4f}")

# Plot loss curve
plt.figure(figsize=(6, 4))
plt.plot(loss, marker='o', label='Training Loss')
plt.title('Training Loss Curve')
plt.xlabel('Epoch')
plt.ylabel('Binary Crossentropy')
plt.legend()
plt.show()
"""

    save_res = client.put(
        "/api/student/files",
        headers=dl_student,
        json={"files": [{"file_path": "train_model.py", "file_content": dl_script}]},
    )
    assert save_res.status_code == 200

    run_res = client.post(
        "/api/student/run",
        headers=dl_student,
        json={"entry_file": "train_model.py", "stdin": ""},
    )
    assert run_res.status_code == 200
    data = run_res.json()
    assert data["exit_code"] == 0, f"Script failed: {data}"
    assert "MLP_TRAINED:" in data["stdout"]
    assert "plot_1.png" in data.get("stderr", "")

    # Verify visual artifact listing
    art_res = client.get("/api/student/artifacts", headers=dl_student)
    assert art_res.status_code == 200
    artifacts = art_res.json().get("artifacts", [])
    plot_art = next((a for a in artifacts if a["path"] == "plot_1.png"), None)
    assert plot_art is not None, f"Artifacts: {artifacts}"
    assert plot_art["type"] == "image"
    assert plot_art["size"] > 1000

    # Verify download of generated image artifact
    img_res = client.get(
        f"/api/student/artifacts/{plot_art['path']}", headers=dl_student
    )
    assert img_res.status_code == 200
    assert img_res.headers.get("content-type") == "image/png"
    assert img_res.content[:8] == b"\x89PNG\r\n\x1a\n", "Must be a valid PNG binary"
