import os
import re
import json
import google.generativeai as genai
from fastapi import HTTPException

# Initialize Gemini
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel('gemini-2.5-flash')

async def _get_gemini_response(prompt: str, force_json: bool = True) -> str:
    """Helper function to get response from Gemini"""
    try:
        config = {
            "temperature": 0.1,
        }
        if force_json:
            config["response_mime_type"] = "application/json"
        
        response = model.generate_content(prompt, generation_config=config)
        return response.text
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error calling Gemini: {str(e)}")

async def analyze_prompt_intent(prompt: str) -> dict:
    """Determine whether the prompt is requesting data transformation, visualization, or statistical analysis."""
    response_format = {
        "intent": "statistical",
        "reason": "Prompt requests statistical analysis",
        "visualization_type": None,
        "transformation_type": None,
        "statistical_type": "correlation"
    }

    input_text = f"""Analyze the following prompt and determine if it's requesting data transformation, visualization, or statistical analysis:

Prompt: {prompt}

Provide a JSON response with:
1. intent: Either 'visualization', 'transformation', or 'statistical'
2. reason: Brief explanation of why this classification was chosen
3. visualization_type: If intent is 'visualization', specify the chart type ('bar', 'line', 'pie', 'scatter', 'area'), else None
4. transformation_type: If intent is 'transformation', specify the operation type ('aggregate', 'filter', 'join', 'compute'), else None
5. statistical_type: If intent is 'statistical', specify the test type ('correlation', 'ttest', 'ztest', 'chi_square'), else None

Example format:
{response_format}"""

    try:
        response = await _get_gemini_response(input_text)
        # Extract JSON from the response
        json_match = re.search(r"\{.*\}", response, re.DOTALL)
        if json_match:
            return json.loads(json_match.group())
        raise HTTPException(status_code=500, detail="Could not parse JSON from response")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error analyzing prompt intent: {str(e)}")

async def get_chart_config(prompt: str, columns: list) -> dict:
    """Generate chart configuration based on natural language prompt."""
    response_format = {
        "chart_type": "bar",
        "x_axis": "date",
        "y_axis": "sales",
        "aggregation": "sum",
        "title": "Total Sales by Date"
    }
    
    input_text = f"""Based on the following prompt, determine the appropriate chart configuration:

Prompt: {prompt}

Available columns: {', '.join(columns)}

Generate a JSON configuration with:
1. chart_type: 'bar', 'line', 'pie', 'scatter', or 'area'
2. x_axis: column name for x-axis
3. y_axis: column name for y-axis
4. aggregation: 'sum', 'average', 'count', or 'none'
5. title: chart title

Example format:
{response_format}"""

    try:
        response = await _get_gemini_response(input_text)
        json_match = re.search(r"\{.*\}", response, re.DOTALL)
        if json_match:
            return json.loads(json_match.group())
        raise HTTPException(status_code=500, detail="Could not parse JSON from response")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generating chart configuration: {str(e)}")

async def get_transformation_code(prompt: str, columns: list) -> str:
    """Generate pandas transformation code based on prompt."""
    columns_str = ", ".join(columns)
    columns_list_formatted = "\n".join([f"- {col}" for col in columns])
    
    input_text = f"""Write Python code to perform the following pandas DataFrame transformation:

User Request: {prompt}

AVAILABLE COLUMNS (use ONLY these exact names, no variations):
{columns_list_formatted}

CRITICAL REQUIREMENTS:
1. The variable 'df' contains the input DataFrame
2. You MUST create a variable called 'transformed_df' with the result
3. Do NOT wrap code in a function - write direct executable statements
4. STRICTLY use column names from the AVAILABLE COLUMNS list above
5. Do NOT create or rename columns unless the user explicitly asks
6. Do NOT add "_numeric" or any suffix to column names
7. Handle missing values appropriately
8. Use proper type conversions if needed

Available variables and imports already loaded:
- df (the input DataFrame)
- pd (pandas)
- np (numpy)
- datetime

CORRECT Examples:

Example 1 - Simple filtering:
transformed_df = df.copy()
# handle cases where CGPA might already be numeric or stored as text
transformed_df['what_is_your_cgpa'] = pd.to_numeric(transformed_df['what_is_your_cgpa'], errors='coerce')
transformed_df = transformed_df[(transformed_df['what_is_your_cgpa'] >= 3.00) & (transformed_df['what_is_your_cgpa'] <= 3.49)]

Example 1b - Text range values (e.g. "3.00 - 3.49"):
transformed_df = df.copy()
# extract first numeric portion from range string then convert
transformed_df['what_is_your_cgpa'] = (
    transformed_df['what_is_your_cgpa']
    .str.extract(r"(\d+\.\d+)")
    .astype(float)
)
transformed_df = transformed_df[(transformed_df['what_is_your_cgpa'] >= 3.00) & (transformed_df['what_is_your_cgpa'] <= 3.49)]

Example 2 - String filtering:
transformed_df = df[df['choose_your_gender'].str.lower() == 'male'].copy()

Example 3 - Multiple conditions:
transformed_df = df.copy()
transformed_df = transformed_df[transformed_df['age'] > 20]
transformed_df = transformed_df[transformed_df['what_is_your_course'] == 'Engineering']

ABSOLUTELY WRONG - NEVER DO THIS:
- Do NOT create new columns like 'what_is_your_cgpa_numeric'
- Do NOT add suffixes to existing column names
- Do NOT use column names not in the AVAILABLE COLUMNS list
- Do NOT define functions
- transformed_df = df[(df['what_is_your_cgpa_numeric'] >= 3.00)]  # WRONG!

MUST USE: Only these exact column names from the list above.

Provide ONLY the executable code that creates transformed_df. No functions, no explanations, no markdown code blocks."""

    try:
        response = await _get_gemini_response(input_text, force_json=False)
        
        # Try to extract from JSON structure first
        try:
            json_data = json.loads(response)
            if isinstance(json_data, list) and len(json_data) > 0:
                response = json_data[0].get('code', response)
            elif isinstance(json_data, dict):
                response = json_data.get('code', response)
        except:
            pass
        
        # Then try to extract from code blocks
        code_match = re.search(r"```python\n(.*?)\n```", response, re.DOTALL)
        code = code_match.group(1) if code_match else response
        code = code.strip()
        
        # If the code defines a function, extract the function body and add the call
        if 'def transform' in code or 'def clean' in code or 'def process' in code:
            # Add a call to the function at the end
            code += "\ntransformed_df = transform_dataframe(df)"
        
        return code
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generating transformation code: {str(e)}")

async def get_statistical_code(prompt: str, columns: list) -> str:
    """Generate pandas code for statistical analysis based on prompt."""
    input_text = f"""Write pandas code to perform the following statistical analysis:

{prompt}

Available columns: {', '.join(columns)}

CRITICAL REQUIREMENTS:
1. The variable 'df' contains the input DataFrame
2. You MUST create a variable called 'stat_df' with the results as a pandas DataFrame
3. Do NOT wrap code in a function - write direct executable statements
4. Handle null values appropriately
5. Convert categorical Yes/No columns to 1/0 before any calculations
6. For analysis involving categories, use groupby and aggregation

Available variables and imports already loaded:
- df (the input DataFrame)
- pd (pandas)
- np (numpy)
- stats (from scipy)

CORRECT Examples:

For categorical analysis (e.g., which group has more stress):
# Convert Yes/No to 1/0 for analysis columns
stress_cols = ['do_you_have_depression', 'do_you_have_anxiety', 'do_you_have_panic_attack']
df_analysis = df.copy()
for col in stress_cols:
    df_analysis[col] = df_analysis[col].map({{'Yes': 1, 'No': 0}})
# Calculate stress score
df_analysis['stress_score'] = df_analysis[stress_cols].sum(axis=1)
# Group by category and get mean
stat_df = df_analysis.groupby('what_is_your_course')['stress_score'].agg(['mean', 'count']).reset_index()
stat_df.columns = ['course', 'avg_stress', 'count']
stat_df = stat_df.sort_values('avg_stress', ascending=False)

For correlation:
correlation = df[['col1', 'col2']].corr()
stat_df = pd.DataFrame(correlation)

For t-test:
t_stat, p_value = stats.ttest_ind(df['group1'].dropna(), df['group2'].dropna())
stat_df = pd.DataFrame({{'t_statistic': [t_stat], 'p_value': [p_value]}})

WRONG - Do NOT do this:
def analyze_data(df):
    return df

Provide ONLY the executable code that creates stat_df. No functions, no explanations."""

    try:
        response = await _get_gemini_response(input_text, force_json=False)
        
        # Try to extract from JSON structure first
        try:
            json_data = json.loads(response)
            if isinstance(json_data, list) and len(json_data) > 0:
                response = json_data[0].get('code', response)
            elif isinstance(json_data, dict):
                response = json_data.get('code', response)
        except:
            pass
        
        # Then try to extract from code blocks
        code_match = re.search(r"```python\n(.*?)\n```", response, re.DOTALL)
        code = code_match.group(1) if code_match else response
        code = code.strip()
        
        # If the code defines a function, extract the function body and add the call
        if 'def analyze' in code or 'def statistical' in code or 'def calculate' in code:
            # Add a call to the function at the end
            code += "\nstat_df = analyze_data(df)" if 'analyze_data' in code else "\nstat_df = statistical_analysis(df)"
        
        return code
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generating statistical code: {str(e)}")
