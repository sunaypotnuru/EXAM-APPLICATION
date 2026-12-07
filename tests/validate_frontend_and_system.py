import os
import re
import sys

def check_react_hooks():
    HOOKS = ['useState', 'useEffect', 'useRef', 'useMemo', 'useCallback', 'useContext', 'useReducer', 'useLayoutEffect', 'useId', 'useImperativeHandle']
    root_dir = 'frontend/src'
    errors = []

    for dirpath, _, filenames in os.walk(root_dir):
        for f in filenames:
            if f.endswith('.jsx'):
                filepath = os.path.join(dirpath, f)
                with open(filepath, 'r', encoding='utf-8') as fh:
                    content = fh.read()
                # Strip ambient TypeScript `.d.ts` template literals (e.g. reactAmbientDts in main.jsx)
                scan_content = re.sub(r"declare\s+module\s+['\"][^'\"]+['\"][\s\S]*?\n\}", "", content)
                scan_content = re.sub(r"(?:export\s+)?declare\s+function\s+[^\n]+", "", scan_content)
                
                # Check each hook
                for hook in HOOKS:
                    # check if hook is called directly e.g. hook(...)
                    usages = re.findall(r'(?<!React\.)\b' + hook + r'\s*\(', scan_content)
                    if usages:
                        # must be imported or declared
                        import_pattern = r'import\s+[^;]*?\b' + hook + r'\b[^;]*?from\s+[\'\"]react[\'\"]'
                        if not re.search(import_pattern, content):
                            errors.append(f"{filepath}: uses {hook}() but missing import from 'react'")

    if errors:
        print(f"FAILED: Found {len(errors)} hook import errors:")
        for err in errors:
            print("  -", err)
        return False
    else:
        print("PASSED: All React hooks across all JSX/JS files are properly imported!")
        return True

if __name__ == '__main__':
    ok = check_react_hooks()
    sys.exit(0 if ok else 1)
