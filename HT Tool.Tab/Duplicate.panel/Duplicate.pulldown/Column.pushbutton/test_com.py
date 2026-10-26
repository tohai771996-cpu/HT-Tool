import System
try:
    excel_type = System.Type.GetTypeFromProgID("Excel.Application")
    excel = System.Activator.CreateInstance(excel_type)
    print("Success: " + str(excel))
    excel.Quit()
except Exception as e:
    print("Error: " + str(e))
