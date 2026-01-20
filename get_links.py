import json

# Configuration
input_filename = 'HOTEL_PARSER_FAILED_CASES.json'
output_filename = 'invoice_links.txt'

try:
    # 1. Open and load the JSON file
    with open(input_filename, 'r') as file:
        data = json.load(file)

    # 2. Open the output file for writing
    with open(output_filename, 'w') as outfile:
        count = 0
        
        # Loop through each object in the JSON list
        for entry in data:
            # Check if attachment_urls exists and is not empty
            if 'attachment_urls' in entry:
                for url in entry['attachment_urls']:
                    # Write the URL to the file + a new line
                    outfile.write(url + '\n')
                    count += 1

    print(f"Success! {count} links have been saved to '{output_filename}'.")

except FileNotFoundError:
    print(f"Error: Could not find '{input_filename}'. Please make sure the file exists.")
except json.JSONDecodeError:
    print(f"Error: '{input_filename}' is not valid JSON.")
except Exception as e:
    print(f"An unexpected error occurred: {e}")