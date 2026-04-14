from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Dict, Any
import pandas as pd
import numpy as np
from scipy import stats
import os
import re
import google.generativeai as genai
from datetime import datetime
from dotenv import load_dotenv
from agents import analyze_prompt_intent, get_chart_config, get_transformation_code, get_statistical_code

load_dotenv()

app = FastAPI()

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
print("API KEY:", os.getenv("GOOGLE_API_KEY"))

# Initialize Gemini
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel('gemini-2.5-flash')

class ChartConfig(BaseModel):
    x_axis: str
    y_axis: str
    aggregation: str
    chart_type: str
    title: str

def process_chart_data(data: List[Dict], config: Dict) -> Dict:
    """Process data according to chart configuration."""
    print(f"Processing chart data with config: {config}")
    df = pd.DataFrame(data)
    
    # Apply aggregation if specified
    if config['aggregation'] != 'none':
        if config['aggregation'] == 'sum':
            df = df.groupby(config['x_axis'])[config['y_axis']].sum().reset_index()
        elif config['aggregation'] == 'average':
            df = df.groupby(config['x_axis'])[config['y_axis']].mean().reset_index()
        elif config['aggregation'] == 'count':
            # For count, we need to handle the case where x and y axis are the same
            if config['x_axis'] == config['y_axis']:
                df = df[config['x_axis']].value_counts().reset_index()
                df.columns = [config['x_axis'], 'count']
                config['y_axis'] = 'count'
            else:
                df = df.groupby(config['x_axis'])[config['y_axis']].count().reset_index()
    
    print(f"Aggregated data: {df}")
    chart_config = {
        'type': config['chart_type'],
        'data': {
            'labels': df[config['x_axis']].tolist(),
            'datasets': [{
                'label': config['y_axis'],
                'data': df[config['y_axis']].tolist(),
                'backgroundColor': [
                    '#FF6384', '#36A2EB', '#FFCE56', '#4BC0C0', '#9966FF',
                    '#FF9F40', '#FF6384', '#36A2EB', '#FFCE56', '#4BC0C0'
                ],
                'borderColor': '#36A2EB',
                'fill': 'true' #config['chart_type'] == 'area'
            }]
        },
        'options': {
            'responsive': 'true',
            'plugins': {
                'title': {
                    'display': 'true',
                    'text': config['title']
                },
                'legend': {
                    'display': 'true'
                }
            },
            'scales': {
                'y': {
                    'beginAtZero': 'true',
                    'title': {
                        'display': 'true',
                        'text': config['y_axis']
                    }
                },
                'x': {
                    'title': {
                        'display': 'true',
                        'text': config['x_axis']
                    }
                }
            }
        }
    }
    
    print(f"Chart configuration generated: {chart_config}")
    return chart_config

def execute_transformation(code: str, df: pd.DataFrame) -> pd.DataFrame:
    """Execute pandas transformation code."""
    print(f"Executing transformation code:\n{code}")
    try:
        # Create a restricted global environment
        allowed_globals = {
            'pd': pd,
            'np': np,
            'df': df,
            'datetime': datetime
        }
        
        # Execute the code
        exec(code, allowed_globals)
        transformed_df = allowed_globals.get('transformed_df')
        
        if transformed_df is None:
            raise ValueError("Transformation did not produce a result")
        
        print(f"Transformation successful, resulting DataFrame with {len(transformed_df)} rows")
        return transformed_df
    except Exception as e:
        print(f"Error executing transformation: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error executing transformation: {str(e)}")

@app.post("/process")
async def process_data(file: UploadFile = File(...), prompt: str = Form(...)):
    try:
        print(f"Received file: {file.filename} and prompt: {prompt}")
        # Read the file into a Spark DataFrame
        extension = os.path.splitext(file.filename)[-1].lower()
        temp_path = f"temp_{datetime.now().strftime('%Y%m%d_%H%M%S')}{extension}"
        
        with open(temp_path, "wb+") as f:
            f.write(file.file.read())
        
        print(f"Temporary file saved at: {temp_path}")
        
        if extension == '.csv':
            df = pd.read_csv(temp_path)
        elif extension in ['.xlsx', '.xls']:
            df = pd.read_excel(temp_path)
        elif extension == '.json':
            df = pd.read_json(temp_path)
        else:
            raise HTTPException(status_code=400, detail="Unsupported file type")
        
        print(f"Loaded DataFrame with columns: {df.columns.tolist()}")
        # Clean column names
        df.columns = [re.sub(r'[^\w\s]', '', col).strip().lower().replace(' ', '_') for col in df.columns]
        
        print(f"Cleaned DataFrame columns: {df.columns.tolist()}")
        # Analyze prompt intent
        intent_analysis = await analyze_prompt_intent(prompt)
        print(f"Intent analysis result: {intent_analysis['intent']}")
        columns = df.columns
        
        if intent_analysis['intent'] == 'visualization':
            # Generate and process visualization
            chart_config = await get_chart_config(prompt, columns.tolist())
            
            # Clean data for JSON serialization
            df_clean = df.replace([np.inf, -np.inf], np.nan).fillna('null')
            visualization = process_chart_data(df_clean.to_dict('records'), chart_config)
            
            response = {
                "type": "visualization",
                "data": df_clean.to_dict('records'),
                "visualization": visualization,
                "config": chart_config
            }
        elif intent_analysis['intent'] == 'statistical':
            # Generate and execute statistical analysis code
            statistical_code = await get_statistical_code(prompt, columns.tolist())
            
            # Create a copy of df for statistical analysis
            df_stats = df.copy()
            
            # Create a restricted global environment
            allowed_globals = {
                'pd': pd,
                'df': df_stats,
                'np': np,
                'stats': stats
            }
            
            # Execute the code
            exec(statistical_code, allowed_globals)
            stat_df = allowed_globals.get('stat_df')
            
            if stat_df is None:
                raise ValueError("Statistical analysis did not produce a result")
            
            # Replace NaN/inf values with None for JSON serialization
            stat_df = stat_df.replace([np.inf, -np.inf], np.nan).fillna('null')
            
            response = {
                "type": "statistical",
                "data": stat_df.to_dict('records'),
                "statistical_type": intent_analysis.get('statistical_type', 'analysis')
            }
        else:
            # Generate and execute transformation
            transformation_code = await get_transformation_code(prompt, columns.tolist())
            transformed_df = execute_transformation(transformation_code, df)
            
            # Replace NaN/inf values with None for JSON serialization
            transformed_df = transformed_df.replace([np.inf, -np.inf], np.nan)
            transformed_df = transformed_df.fillna('null')
            
            response = {
                "type": "transformation",
                "data": transformed_df.to_dict('records'),
                "columns": transformed_df.columns.tolist(),
                "rows": len(transformed_df)
            }
        
        return response
        
    except Exception as e:
        print(f"Error during processing: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
            print(f"Temporary file removed: {temp_path}")

# Mount static files and serve frontend
if os.path.exists("static"):
    app.mount("/assets", StaticFiles(directory="static/assets"), name="assets")
    
    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        """Serve the frontend application"""
        # Serve API routes normally
        if full_path.startswith("process"):
            return
        
        # For root or any other path, serve index.html
        static_file = os.path.join("static", full_path)
        if os.path.exists(static_file) and os.path.isfile(static_file):
            return FileResponse(static_file)
        return FileResponse("static/index.html")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
