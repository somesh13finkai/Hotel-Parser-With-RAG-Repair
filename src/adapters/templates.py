class TemplateManager:
    def __init__(self, db_adapter):
        self.collection = db_adapter.db["vendor_templates"]

    def get_template(self, gst_number):
        if not gst_number: return None
        template_doc = self.collection.find_one({"_id": gst_number})
        if template_doc:
            return template_doc.get("template_structure")
        return None

    def learn_template(self, gst_number, final_data):
        if not gst_number: return
        template_structure = {}
        for k, v in final_data.items():
            if v not in [None, "", 0, 0.0]:
                template_structure[k] = "EXTRACT_THIS"

        payload = {
            "_id": gst_number,
            "template_structure": template_structure,
            "updated_at": "NOW" 
        }
        self.collection.update_one({"_id": gst_number}, {"$set": payload}, upsert=True)