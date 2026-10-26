import sys
sys.path.append('..\shared_ui')
import py_compile
try:
    py_compile.compile('..\shared_ui\dup_view.py')
    print('Syntax OK')
except Exception as e:
    print('Syntax Error: ' + str(e))
