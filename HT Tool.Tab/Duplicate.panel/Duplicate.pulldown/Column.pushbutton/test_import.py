import sys
sys.path.append('..\shared_ui')
try:
    import dup_view
    print('Import successful')
except Exception as e:
    print('Error: ' + str(e))
