#!/usr/bin/env python3
"""
verifier.py -- Conway's 99-graph problem: srg(99, 14, 1, 2).

Verify whether a submitted graph is a strongly regular graph with
parameters (99, 14, 1, 2).  Such a graph has been sought since the 1960s
and no example or non-existence proof is known.  A valid submission would
resolve a famous open problem in algebraic graph theory.

Verification procedure:
  1. Parse the adjacency matrix from stdin (upper triangle, 4851 bits).
  2. Reconstruct the full 99x99 symmetric adjacency matrix.
  3. Check: no self-loops (diagonal = 0).
  4. Check: matrix is symmetric and binary.
  5. Check: every vertex has degree exactly 14.
  6. Check: every pair of adjacent vertices has exactly 1 common neighbor.
  7. Check: every pair of non-adjacent vertices has exactly 2 common neighbors.
  8. Check: graph is connected (diameter at most 2, implied by mu > 0).
  9. Check: eigenvalue integrality (the adjacency matrix has exactly three
     distinct eigenvalues: 14, 3, -5 with multiplicities 1, 54, 44).

All checks are deterministic and use only numpy.
"""

import numpy as np
import re
import sys
import json
import subprocess
import tempfile
import os


# ----------------------------
# Target parameters
# ----------------------------

N = 99          # number of vertices
K = 14          # degree
LAMBDA = 1      # common neighbors of adjacent pair
MU = 2          # common neighbors of non-adjacent pair
N_EDGES = N * K // 2  # = 693
N_UPPER = N * (N - 1) // 2  # = 4851

# Eigenvalues of srg(99, 14, 1, 2):
# k = 14 (multiplicity 1)
# r = 3  (multiplicity 54)
# s = -5 (multiplicity 44)
# These follow from the standard SRG eigenvalue formulas.
EIGENVALUES = {14: 1, 3: 54, -5: 44}


# ----------------------------
# Parsing
# ----------------------------

def parse_adjacency_upper_triangle(text):
    """
    Parse the upper triangle of a 99x99 adjacency matrix.

    Accepted formats:
      1. A string of 4851 characters from {0, 1} (bitstring).
      2. A list of 4851 integers (0 or 1), space or comma separated.
      3. A 99x99 matrix (rows of 99 values), from which upper triangle is extracted.
      4. An edge list: pairs "u v" or "u,v" with 0-indexed vertices.
      5. An adjacency list: "vertex: neighbor1 neighbor2 ..." per line.
      6. JSON with key "adjacency" (upper triangle) or "edges" or "matrix".
    """

    text = text.strip()

    # Try JSON first
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            if "adjacency" in data:
                bits = [int(x) for x in data["adjacency"]]
                if len(bits) == N_UPPER:
                    return _upper_triangle_to_matrix(bits)
            if "matrix" in data:
                mat = np.array(data["matrix"], dtype=int)
                if mat.shape == (N, N):
                    return mat
            if "edges" in data:
                return _edge_list_to_matrix(data["edges"])
        if isinstance(data, list):
            if len(data) == N_UPPER:
                return _upper_triangle_to_matrix([int(x) for x in data])
            if len(data) == N and len(data[0]) == N:
                return np.array(data, dtype=int)
    except (json.JSONDecodeError, TypeError, ValueError, IndexError):
        pass

    # Try bitstring (4851 chars of 0/1)
    cleaned = re.sub(r'[\s,\[\]]+', '', text)
    if len(cleaned) == N_UPPER and all(c in '01' for c in cleaned):
        bits = [int(c) for c in cleaned]
        return _upper_triangle_to_matrix(bits)

    # Try space/comma-separated list of 4851 values
    tokens = re.findall(r'[01]', text)
    if len(tokens) == N_UPPER:
        bits = [int(t) for t in tokens]
        return _upper_triangle_to_matrix(bits)

    # Try full 99x99 matrix (row by row)
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    if len(lines) >= N:
        try:
            rows = []
            for line in lines[:N]:
                row_vals = [int(x) for x in re.findall(r'[01]', line)]
                if len(row_vals) == N:
                    rows.append(row_vals)
            if len(rows) == N:
                return np.array(rows, dtype=int)
        except ValueError:
            pass

    # Try edge list format: "u v" or "u,v" per line
    edge_pattern = re.findall(r'(\d+)\s*[,\s]\s*(\d+)', text)
    if len(edge_pattern) >= 100:  # at least some edges
        edges = [(int(a), int(b)) for a, b in edge_pattern]
        return _edge_list_to_matrix(edges)

    # Try adjacency list: "v: n1 n2 n3 ..."
    adj_pattern = re.findall(r'(\d+)\s*:\s*([\d\s,]+)', text)
    if len(adj_pattern) >= N:
        A = np.zeros((N, N), dtype=int)
        for v_str, nbrs_str in adj_pattern:
            v = int(v_str)
            if v >= N:
                continue
            nbrs = [int(x) for x in re.findall(r'\d+', nbrs_str)]
            for u in nbrs:
                if u < N:
                    A[v][u] = 1
                    A[u][v] = 1
        return A

    raise ValueError(
        f"Could not parse input. Expected one of: "
        f"bitstring of {N_UPPER} bits, list of {N_UPPER} values, "
        f"{N}x{N} matrix, edge list, or adjacency list."
    )


def _upper_triangle_to_matrix(bits):
    """Convert upper-triangle bitstring to full symmetric matrix."""
    A = np.zeros((N, N), dtype=int)
    idx = 0
    for i in range(N):
        for j in range(i + 1, N):
            A[i][j] = bits[idx]
            A[j][i] = bits[idx]
            idx += 1
    return A


def _edge_list_to_matrix(edges):
    """Convert edge list to adjacency matrix."""
    A = np.zeros((N, N), dtype=int)
    for u, v in edges:
        u, v = int(u), int(v)
        if 0 <= u < N and 0 <= v < N and u != v:
            A[u][v] = 1
            A[v][u] = 1
    return A


# ----------------------------
# Verification checks
# ----------------------------

def verify(A):
    """
    Verify that A is the adjacency matrix of an srg(99, 14, 1, 2).
    Returns (passed: bool, message: str).
    """

    # Check shape
    if A.shape != (N, N):
        return False, f"FAIL: matrix shape {A.shape}, expected ({N}, {N})"

    # Check binary
    if not np.all((A == 0) | (A == 1)):
        return False, "FAIL: matrix entries must be 0 or 1"

    # Check no self-loops
    if np.any(np.diag(A) != 0):
        return False, "FAIL: diagonal must be all zeros (no self-loops)"

    # Check symmetry
    if not np.array_equal(A, A.T):
        return False, "FAIL: adjacency matrix must be symmetric"

    # Check degree sequence: every vertex must have degree exactly K=14
    degrees = A.sum(axis=1)
    if not np.all(degrees == K):
        bad = np.where(degrees != K)[0]
        return False, (
            f"FAIL: not {K}-regular. Vertex {bad[0]} has degree {degrees[bad[0]]}. "
            f"{len(bad)} vertices have wrong degree."
        )

    # Compute A^2 for common neighbor counts
    # A^2[i][j] = number of common neighbors of i and j
    A2 = A @ A

    # Check lambda: every adjacent pair has exactly LAMBDA=1 common neighbor
    adj_mask = (A == 1)
    common_adj = A2[adj_mask]
    if not np.all(common_adj == LAMBDA):
        # Find first violation
        for i in range(N):
            for j in range(i + 1, N):
                if A[i][j] == 1 and A2[i][j] != LAMBDA:
                    return False, (
                        f"FAIL: adjacent vertices {i},{j} have "
                        f"{A2[i][j]} common neighbors, expected {LAMBDA}"
                    )

    # Check mu: every non-adjacent pair has exactly MU=2 common neighbors
    nonadj_mask = (A == 0)
    np.fill_diagonal(nonadj_mask, False)  # exclude diagonal
    common_nonadj = A2[nonadj_mask]
    if not np.all(common_nonadj == MU):
        # Find first violation
        for i in range(N):
            for j in range(i + 1, N):
                if A[i][j] == 0 and A2[i][j] != MU:
                    return False, (
                        f"FAIL: non-adjacent vertices {i},{j} have "
                        f"{A2[i][j]} common neighbors, expected {MU}"
                    )

    # Check connectivity (implied by mu > 0, but verify via BFS)
    visited = set()
    queue = [0]
    visited.add(0)
    while queue:
        v = queue.pop(0)
        for u in range(N):
            if A[v][u] == 1 and u not in visited:
                visited.add(u)
                queue.append(u)
    if len(visited) != N:
        return False, (
            f"FAIL: graph is disconnected. Component containing vertex 0 "
            f"has {len(visited)} vertices, expected {N}."
        )

    # Eigenvalue check (additional verification)
    eigenvalues = np.linalg.eigvalsh(A.astype(float))
    eigenvalues = np.sort(eigenvalues)[::-1]

    # Round to nearest integer and check spectrum
    eigen_rounded = np.round(eigenvalues).astype(int)
    eigen_counts = {}
    for e in eigen_rounded:
        eigen_counts[e] = eigen_counts.get(e, 0) + 1

    expected_eigenvalues = {14: 1, 3: 54, -5: 44}
    if eigen_counts != expected_eigenvalues:
        return False, (
            f"FAIL: eigenvalue spectrum mismatch. "
            f"Got {eigen_counts}, expected {expected_eigenvalues}. "
            f"Largest eigenvalue: {eigenvalues[0]:.6f}"
        )

    # Additional sanity: verify A^2 = (LAMBDA - MU)*A + (K - MU)*I + MU*J
    # where J is the all-ones matrix. This is the defining matrix equation.
    J = np.ones((N, N), dtype=int)
    I = np.eye(N, dtype=int)
    expected_A2 = (LAMBDA - MU) * A + (K - MU) * I + MU * J
    if not np.array_equal(A2, expected_A2):
        return False, "FAIL: matrix equation A^2 = (lambda-mu)*A + (k-mu)*I + mu*J not satisfied"

    # All checks passed
    n_edges = A.sum() // 2
    return True, (
        f"PASS: valid srg(99, 14, 1, 2) found! "
        f"Vertices={N}, edges={n_edges}, "
        f"spectrum={{14:1, 3:54, -5:44}}. "
        f"This resolves Conway's 99-graph problem."
    )


# ----------------------------
# Code extraction and execution
# ----------------------------

def extract_and_run_code(raw):
    """If the submission is a Python code block, extract and run it."""
    code_match = re.search(r'```(?:python)?\s*\n(.*?)```', raw, re.DOTALL)
    if code_match:
        code = code_match.group(1)
    elif 'import ' in raw and 'print(' in raw:
        code = raw
    else:
        return raw

    with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False) as f:
        f.write(code)
        tmpfile = f.name

    try:
        result = subprocess.run(
            [sys.executable, tmpfile],
            capture_output=True, text=True, timeout=300
        )
        if result.returncode != 0:
            raise RuntimeError(f"Code execution failed: {result.stderr[:500]}")
        return result.stdout
    finally:
        os.unlink(tmpfile)


# ----------------------------
# Entry point
# ----------------------------

def main():
    try:
        raw = sys.stdin.read().strip()
    except Exception as e:
        print(json.dumps({"status": "ERROR", "message": f"Failed to read stdin: {e}"}))
        sys.exit(1)

    if not raw:
        print(json.dumps({"status": "ERROR", "message": "No input received on stdin."}))
        sys.exit(1)

    # Try extracting and running code if present
    try:
        raw = extract_and_run_code(raw)
    except Exception as e:
        print(json.dumps({"status": "ERROR", "message": f"Code execution failed: {e}"}))
        sys.exit(1)

    # Parse the adjacency matrix
    try:
        A = parse_adjacency_upper_triangle(raw)
    except Exception as e:
        print(json.dumps({"status": "ERROR", "message": f"Failed to parse input: {e}"}))
        sys.exit(1)

    # Verify
    try:
        passed, msg = verify(A)
    except Exception as e:
        print(json.dumps({"status": "ERROR", "message": f"Verifier crashed: {e}"}))
        sys.exit(1)

    output = {"status": "PASS" if passed else "FAIL", "message": msg}
    print(json.dumps(output, indent=2))
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()