import os
import re
import pdfplumber
import docx
from flask import Flask, request, jsonify, render_template, session

app = Flask(__name__)
app.secret_key = os.urandom(24)

UPLOAD_FOLDER = os.path.join(os.getcwd(), 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Global variable or session storage to hold parsed resume text
# For a simple demo, we can store parsed resumes in the session or a simple global dict keyed by session ID
parsed_resumes = {}

def get_session_id():
    if 'session_uuid' not in session:
        session['session_uuid'] = os.urandom(16).hex()
    return session['session_uuid']

def extract_text_from_pdf(pdf_path):
    text = ""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
    except Exception as e:
        print(f"Error parsing PDF: {e}")
    return text

def extract_text_from_docx(docx_path):
    text = ""
    try:
        doc = docx.Document(docx_path)
        for para in doc.paragraphs:
            if para.text:
                text += para.text + "\n"
    except Exception as e:
        print(f"Error parsing DOCX: {e}")
    return text

def answer_question_locally(resume_text, question):
    words = re.findall(r'\w+', question.lower())
    stopwords = {'what', 'is', 'the', 'a', 'an', 'in', 'on', 'at', 'of', 'for', 'to', 'and', 'or', 'with', 'about', 'how', 'who', 'where', 'why', 'can', 'you', 'tell', 'me', 'more', 'details', 'show', 'please'}
    keywords = [w for w in words if w not in stopwords and len(w) > 2]
    
    if not keywords:
        return "I could not identify the key topics in your question. Could you please ask about specific details (e.g. skills, experience, contact info, education)?"
    
    # Split resume into paragraphs/lines
    paragraphs = [p.strip() for p in resume_text.split('\n') if len(p.strip()) > 10]
    
    scored_paragraphs = []
    for para in paragraphs:
        score = 0
        para_lower = para.lower()
        for kw in keywords:
            if kw in para_lower:
                score += 1
                # Bonus score for exact word boundaries
                if re.search(r'\b' + re.escape(kw) + r'\b', para_lower):
                    score += 2
        if score > 0:
            scored_paragraphs.append((score, para))
            
    scored_paragraphs.sort(key=lambda x: x[0], reverse=True)
    
    if not scored_paragraphs:
        return "I scanned the resume but couldn't find matching keywords. Feel free to ask another question about the candidate's skills, background, or projects."
    
    # Construct answer using the top scoring sentences/paragraphs
    top_matches = [p[1] for p in scored_paragraphs[:4]]
    response = "Here is what I found in the resume regarding your question:\n\n"
    for match in top_matches:
        response += f"• {match}\n"
    return response

def answer_question_with_gemini(resume_text, question, api_key):
    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel('gemini-1.5-flash')
        
        prompt = f"""
You are an expert AI Resume Assistant. You are helper chatbot designed to answer questions about a candidate's resume.
Answer the user's question accurately and professionally based ONLY on the provided resume content.
If the answer cannot be found in the resume, state clearly that the information is not mentioned in the resume. Keep the response concise, structured, and easy to read.

Candidate's Resume Text:
---
{resume_text}
---

User's Question: {question}

Helpful Response:
"""
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        print(f"Gemini API Error: {e}")
        return f"*(Gemini API connection error; falling back to local analysis)*\n\n" + answer_question_locally(resume_text, question)

def calculate_ats_score_locally(resume_text, jd_text):
    resume_lower = resume_text.lower()
    jd_lower = jd_text.lower()
    
    def get_keywords(text):
        words = re.findall(r'\b[a-zA-Z]{3,20}\b', text)
        stopwords = {
            'and', 'the', 'for', 'with', 'you', 'that', 'this', 'are', 'from', 'our', 'will', 'your', 'about',
            'have', 'has', 'had', 'been', 'were', 'was', 'are', 'this', 'that', 'but', 'not', 'can', 'should',
            'work', 'role', 'team', 'jobs', 'must', 'need', 'meet', 'join', 'help', 'good', 'great', 'high',
            'plus', 'like', 'other', 'their', 'them', 'they', 'than', 'then', 'into', 'upon', 'such', 'some',
            'very', 'also', 'both', 'each', 'many', 'most', 'some', 'well', 'here', 'there', 'when', 'where',
            'who', 'whom', 'whose', 'why', 'how', 'which', 'what', 'please', 'required', 'desired', 'ideal',
            'candidate', 'position', 'duties', 'responsibilities', 'qualifications', 'requirements'
        }
        return set([w for w in words if w not in stopwords])
        
    resume_words = get_keywords(resume_lower)
    jd_words = get_keywords(jd_lower)
    
    if not jd_words:
        return {
            "score": 0,
            "matched_keywords": [],
            "missing_keywords": [],
            "sections_found": [],
            "sections_missing": [],
            "feedback": "Please enter a valid job description containing key details.",
            "tailoring_tips": ["Include skills and duties in the job description to get a match score."]
        }
        
    matched_keywords = list(jd_words.intersection(resume_words))
    missing_keywords = list(jd_words.difference(resume_words))
    
    matched_keywords_display = sorted(matched_keywords, key=len, reverse=True)[:10]
    missing_keywords_display = sorted(missing_keywords, key=len, reverse=True)[:10]
    
    kw_match_ratio = len(matched_keywords) / len(jd_words)
    kw_score = int(kw_match_ratio * 100)
    
    sections = {
        "Experience": ["experience", "employment", "history", "work", "job", "career", "professional"],
        "Education": ["education", "degree", "university", "college", "school", "academic", "bachelor", "master"],
        "Skills": ["skills", "technologies", "languages", "expertise", "proficiencies", "technical"],
        "Projects": ["projects", "portfolio", "accomplishments", "personal projects", "publications"],
        "Contact Info": ["email", "phone", "contact", "address", "linkedin", "github", "tel", "mobile"]
    }
    
    found_sections = []
    missing_sections = []
    for sec, keywords in sections.items():
        found = False
        for kw in keywords:
            if kw in resume_lower:
                found = True
                break
        if found:
            found_sections.append(sec)
        else:
            missing_sections.append(sec)
            
    section_score = (len(found_sections) / len(sections)) * 100
    
    overall_score = int((kw_score * 0.7) + (section_score * 0.3))
    overall_score = max(15, min(95, overall_score))
    
    feedback = f"Your resume matches about {overall_score}% of the target job description. "
    tailoring_tips = []
    
    if overall_score >= 80:
        feedback += "Excellent match! Your resume is highly aligned with this role."
        tailoring_tips.append("Review formatting to ensure ATS parsers can read your margins and headers.")
        tailoring_tips.append("Make sure your contact information is up to date and at the top of the resume.")
    elif overall_score >= 50:
        feedback += "Moderate match. Consider adding more keywords from the job description to improve alignment."
        if missing_keywords_display:
            tailoring_tips.append(f"Incorporate missing keywords like: {', '.join(missing_keywords_display[:3])}.")
        if missing_sections:
            tailoring_tips.append(f"Consider adding missing standard sections: {', '.join(missing_sections)}.")
        tailoring_tips.append("Ensure your job titles match standard industry naming conventions.")
    else:
        feedback += "Low match. You should customize your resume's experience and skills section to reflect the keywords in the job description."
        if missing_keywords_display:
            tailoring_tips.append(f"Integrate key terms such as: {', '.join(missing_keywords_display[:4])}.")
        if missing_sections:
            tailoring_tips.append(f"Create dedicated sections for: {', '.join(missing_sections)}.")
        tailoring_tips.append("Reword your job bullet points to use strong action verbs matching the JD responsibilities.")
        
    return {
        "score": overall_score,
        "matched_keywords": matched_keywords_display,
        "missing_keywords": missing_keywords_display,
        "sections_found": found_sections,
        "sections_missing": missing_sections,
        "feedback": feedback,
        "tailoring_tips": tailoring_tips
    }

def calculate_ats_score_with_gemini(resume_text, jd_text, api_key):
    try:
        import google.generativeai as genai
        import json
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel('gemini-1.5-flash')
        
        prompt = f"""
You are an expert Applicant Tracking System (ATS) analyzer.
Evaluate the candidate's resume against the provided Job Description.

Analyze the similarity, skills alignment, structure, and readability of the resume compared to the job description.
Return your evaluation ONLY as a valid JSON object. Do not include any markdown wrap like ```json or ```, just return the raw JSON. The JSON must follow this schema:
{{
    "score": <integer overall match score between 0 and 100>,
    "matched_keywords": [<list of matched skills/keywords found in both (max 10)>],
    "missing_keywords": [<list of critical skills/keywords in the JD that are missing or weak in the resume (max 10)>],
    "sections_found": [<list of key standard resume sections found from [Experience, Education, Skills, Projects, Contact Info]>],
    "sections_missing": [<list of key standard resume sections missing from [Experience, Education, Skills, Projects, Contact Info]>],
    "feedback": "<general feedback summary and score justification>",
    "tailoring_tips": [<list of specific, actionable tips to increase this ATS score (max 4)>]
}}

Resume:
---
{resume_text}
---

Job Description:
---
{jd_text}
---

Valid JSON Response:
"""
        response = model.generate_content(prompt)
        resp_text = response.text.strip()
        if resp_text.startswith("```"):
            lines = resp_text.split('\n')
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines[-1].startswith("```"):
                lines = lines[:-1]
            resp_text = '\n'.join(lines).strip()
            
        data = json.loads(resp_text)
        return data
    except Exception as e:
        print(f"Gemini ATS Error: {e}")
        fallback_data = calculate_ats_score_locally(resume_text, jd_text)
        fallback_data["feedback"] = f"*(Gemini analysis failed: {str(e)}. Using local keyword matching instead)*\n\n" + fallback_data["feedback"]
        return fallback_data

@app.route('/score', methods=['POST'])
def score():
    data = request.json or {}
    jd = data.get('jd', '').strip()
    api_key = data.get('api_key', '').strip() or os.environ.get("GEMINI_API_KEY", "")
    
    if not jd:
        return jsonify({'error': 'Job description cannot be empty.'}), 400
        
    sess_id = get_session_id()
    resume_text = parsed_resumes.get(sess_id)
    
    if not resume_text:
        return jsonify({'error': 'No resume has been uploaded yet. Please upload a resume first.'}), 400
        
    if api_key:
        score_data = calculate_ats_score_with_gemini(resume_text, jd, api_key)
        score_data["analysis_mode"] = "Gemini AI Evaluation"
    else:
        score_data = calculate_ats_score_locally(resume_text, jd)
        score_data["analysis_mode"] = "Local Keyword Matching"
        
    return jsonify(score_data)

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'resume' not in request.files:
        return jsonify({'error': 'No file part in the request'}), 400
    
    file = request.files['resume']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    if file:
        filename = file.filename
        ext = os.path.splitext(filename)[1].lower()
        if ext not in ['.pdf', '.docx']:
            return jsonify({'error': 'Unsupported file format. Please upload PDF or DOCX.'}), 400
            
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        
        # Parse based on file type
        if ext == '.pdf':
            text = extract_text_from_pdf(file_path)
        else:
            text = extract_text_from_docx(file_path)
            
        if not text.strip():
            return jsonify({'error': 'Failed to extract text from the file or the file is empty.'}), 400
            
        sess_id = get_session_id()
        parsed_resumes[sess_id] = text
        
        return jsonify({
            'success': True,
            'filename': filename,
            'message': 'Resume uploaded and parsed successfully!',
            'char_count': len(text)
        })

@app.route('/chat', methods=['POST'])
def chat():
    data = request.json or {}
    question = data.get('question', '').strip()
    api_key = data.get('api_key', '').strip() or os.environ.get("GEMINI_API_KEY", "")
    
    if not question:
        return jsonify({'error': 'Question cannot be empty.'}), 400
        
    sess_id = get_session_id()
    resume_text = parsed_resumes.get(sess_id)
    
    if not resume_text:
        return jsonify({'error': 'No resume has been uploaded yet. Please upload a resume first.'}), 400
        
    if api_key:
        answer = answer_question_with_gemini(resume_text, question, api_key)
    else:
        answer = answer_question_locally(resume_text, question)
        
    return jsonify({
        'answer': answer
    })

if __name__ == '__main__':
    app.run(debug=True, port=5000)
