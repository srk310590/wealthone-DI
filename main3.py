"""
Flask application for uploading PDF files and processing them using Azure Document Intelligence
with prebuilt-idDocument and prebuilt-ocr services.
"""

from flask import Flask, request, render_template, jsonify, send_from_directory
from werkzeug.utils import secure_filename
from azure.core.credentials import AzureKeyCredential
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
import os
import json
from datetime import datetime

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size
app.config['ALLOWED_EXTENSIONS'] = {'pdf', 'png', 'jpg', 'jpeg'}

# Azure Document Intelligence credentials
# Replace these with your actual credentials or use environment variables
#ENDPOINT = os.getenv('AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT', '').rstrip('/')
#KEY = os.getenv('AZURE_DOCUMENT_INTELLIGENCE_KEY', '')

# Create uploads directory if it doesn't exist
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

def allowed_file(filename):
    """Check if the file extension is allowed."""
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']

def get_document_intelligence_client():
    """Initialize and return Document Intelligence client."""
    return DocumentIntelligenceClient(
        endpoint=ENDPOINT,
        credential=AzureKeyCredential(KEY)
    )

def get_content_type(filename):
    """Get content type based on file extension."""
    ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
    content_types = {
        'pdf': 'application/pdf',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg'
    }
    return content_types.get(ext, 'application/pdf')

def process_id_document(file_path):
    """Process document using prebuilt-idDocument model."""
    try:
        client = get_document_intelligence_client()
        content_type = get_content_type(file_path)
        
        with open(file_path, 'rb') as f:
            file_bytes = f.read()
        
        poller = client.begin_analyze_document(
            "prebuilt-idDocument",
            body=file_bytes,
            content_type=content_type
        )
        
        result = poller.result()
        
        extracted_data = {
            'documents': []
        }
        
        if result.documents:
            for idx, id_document in enumerate(result.documents):
                doc_data = {
                    'document_index': idx + 1,
                    'fields': {}
                }
                
                # Extract all available fields
                field_mappings = {
                    'FirstName': ('value_string', 'First Name'),
                    'LastName': ('value_string', 'Last Name'),
                    'DocumentNumber': ('value_string', 'Document Number'),
                    'DateOfBirth': ('value_date', 'Date of Birth'),
                    'DateOfExpiration': ('value_date', 'Date of Expiration'),
                    'Sex': ('content', 'Sex'),
                    'Address': ('value_address', 'Address'),
                    'CountryRegion': ('value_country_region', 'Country/Region'),
                    'Region': ('value_string', 'Region'),
                    'DocumentType': ('value_string', 'Document Type'),
                    'Nationality': ('value_string', 'Nationality'),
                    'MachineReadableZone': ('value_object', 'Machine Readable Zone')
                }
                
                for field_key, (value_attr, display_name) in field_mappings.items():
                    field = id_document.fields.get(field_key)
                    if field:
                        value = getattr(field, value_attr, None)
                        doc_data['fields'][display_name] = {
                            'value': str(value) if value else None,
                            'confidence': field.confidence
                        }
                
                extracted_data['documents'].append(doc_data)
        
        return extracted_data, None
    except Exception as e:
        return None, str(e)

def process_ocr(file_path):
    """Process document using prebuilt-ocr model."""
    try:
        client = get_document_intelligence_client()
        content_type = get_content_type(file_path)
        
        with open(file_path, 'rb') as f:
            file_bytes = f.read()
        
        poller = client.begin_analyze_document(
            "prebuilt-read",
            body=file_bytes,
            content_type=content_type
        )
        
        result = poller.result()
        
        extracted_data = {
            'content': result.content if hasattr(result, 'content') else '',
            'pages': [],
            'styles': []
        }
        
        # Extract styles information
        if hasattr(result, 'styles') and result.styles:
            for style in result.styles:
                extracted_data['styles'].append({
                    'is_handwritten': style.is_handwritten if hasattr(style, 'is_handwritten') else False,
                    'confidence': style.confidence if hasattr(style, 'confidence') else None
                })
        
        # Extract page information
        if hasattr(result, 'pages') and result.pages:
            for page in result.pages:
                page_data = {
                    'page_number': page.page_number,
                    'width': page.width,
                    'height': page.height,
                    'unit': page.unit if hasattr(page, 'unit') else None,
                    'lines': [],
                    'words': []
                }
                
                # Extract lines
                if hasattr(page, 'lines') and page.lines:
                    for line_idx, line in enumerate(page.lines):
                        line_data = {
                            'line_number': line_idx + 1,
                            'content': line.content,
                            'polygon': line.polygon if hasattr(line, 'polygon') else None,
                            'confidence': line.confidence if hasattr(line, 'confidence') else None
                        }
                        page_data['lines'].append(line_data)
                
                # Extract words
                if hasattr(page, 'words') and page.words:
                    for word in page.words:
                        word_data = {
                            'content': word.content,
                            'confidence': word.confidence if hasattr(word, 'confidence') else None,
                            'polygon': word.polygon if hasattr(word, 'polygon') else None
                        }
                        page_data['words'].append(word_data)
                
                extracted_data['pages'].append(page_data)
        
        return extracted_data, None
    except Exception as e:
        return None, str(e)

@app.route('/')
def index():
    """Render the main upload page."""
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    """Handle file upload and process with both services."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part in the request'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_{filename}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        
        # Get which services to use
        use_id_document = request.form.get('use_id_document', 'true').lower() == 'true'
        use_ocr = request.form.get('use_ocr', 'true').lower() == 'true'
        
        results = {
            'filename': filename,
            'upload_time': datetime.now().isoformat(),
            'id_document': None,
            'ocr': None,
            'errors': []
        }
        
        # Process with prebuilt-idDocument
        if use_id_document:
            id_doc_data, error = process_id_document(file_path)
            if error:
                results['errors'].append(f'ID Document processing error: {error}')
            else:
                results['id_document'] = id_doc_data
        
        # Process with prebuilt-ocr
        if use_ocr:
            ocr_data, error = process_ocr(file_path)
            if error:
                results['errors'].append(f'OCR processing error: {error}')
            else:
                results['ocr'] = ocr_data
        
        # Clean up uploaded file (optional - you may want to keep it)
        # os.remove(file_path)
        
        return jsonify(results), 200
    
    return jsonify({'error': 'Invalid file type. Allowed types: PDF, PNG, JPG, JPEG'}), 400

@app.route('/process/id-document', methods=['POST'])
def process_id_document_endpoint():
    """Process uploaded file using prebuilt-idDocument only."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part in the request'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_{filename}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        
        id_doc_data, error = process_id_document(file_path)
        
        if error:
            return jsonify({'error': error}), 500
        
        return jsonify({
            'filename': filename,
            'processing_time': datetime.now().isoformat(),
            'result': id_doc_data
        }), 200
    
    return jsonify({'error': 'Invalid file type'}), 400

@app.route('/process/ocr', methods=['POST'])
def process_ocr_endpoint():
    """Process uploaded file using prebuilt-ocr only."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part in the request'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_{filename}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        
        ocr_data, error = process_ocr(file_path)
        
        if error:
            return jsonify({'error': error}), 500
        
        return jsonify({
            'filename': filename,
            'processing_time': datetime.now().isoformat(),
            'result': ocr_data
        }), 200
    
    return jsonify({'error': 'Invalid file type'}), 400

if __name__ == '__main__':
    # Check if credentials are set
    if ENDPOINT == 'YOUR_FORM_RECOGNIZER_ENDPOINT' or KEY == 'YOUR_FORM_RECOGNIZER_KEY':
        print("Warning: Please set your Azure Document Intelligence credentials!")
        print("You can set them as environment variables:")
        print("  export AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT='your_endpoint'")
        print("  export AZURE_DOCUMENT_INTELLIGENCE_KEY='your_key'")
        print("Or update the ENDPOINT and KEY variables in the code.")
    
    app.run(debug=True, host='0.0.0.0', port=5001)

