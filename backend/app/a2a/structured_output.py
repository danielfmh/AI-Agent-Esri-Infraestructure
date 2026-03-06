"""Structured Output Schemas for LLM responses.

These schemas define the expected JSON structure for various LLM decisions.
This replaces hardcoded heuristics with LLM-driven decisions.
"""

# Schema for Planner decisions
PLANNER_SCHEMA = """
{
    "intent": "query|visualize|analyze|navigate|both|greeting|help",
    "agents": ["executor", "visualizer"],
    "parameters": {
        "location": "string or null",
        "filters": {"field": "value or expression"},
        "orderByFields": "field ASC/DESC or null",
        "resultRecordCount": "number or null",
        "outStatistics": "array or null",
        "groupByFieldsForStatistics": "string or null",
        "layer_type": "string",
        "visualize_by": "category or null",
        "action": "brief description"
    },
    "reasoning": "explanation of decision",
    "response": "only for greeting/help intents"
}
"""

# Schema for Planner clarification requests
PLANNER_CLARIFICATION_SCHEMA = """
{
    "needs_clarification": true,
    "partial_understanding": "what we understood so far",
    "questions": [
        {
            "question": "the question to ask",
            "options": ["option1", "option2", "option3"],
            "context": "why we need this",
            "required": true
        }
    ]
}
"""

# Schema for Executor query decisions
EXECUTOR_QUERY_SCHEMA = """
{
    "where_clause": "SQL WHERE clause or 1=1",
    "order_by_fields": "field ASC/DESC or null",
    "result_record_count": "number",
    "out_fields": "* or comma-separated fields",
    "reasoning": "explanation of field mapping and query logic",
    "field_mapping": {"user_term": "actual_field"}
}
"""

# Schema for Visualizer decisions
VISUALIZER_SCHEMA = """
{
    "renderer": {
        "type": "simple|class-breaks|unique-value",
        "field": "field_name or null",
        "symbol": {
            "type": "simple-marker|simple-line|simple-fill",
            "color": [r, g, b, a],
            "size": "number (for points)",
            "width": "number (for lines)",
            "outline": {"color": [r,g,b,a], "width": "number"}
        },
        "class_breaks": [
            {"min": "number", "max": "number", "label": "string", "symbol": {...}}
        ],
        "unique_values": [
            {"value": "string", "label": "string", "symbol": {...}}
        ],
        "default_symbol": {...}
    },
    "cluster": {
        "enabled": "boolean",
        "radius": "string like 100px"
    },
    "camera": {
        "center": [lon, lat],
        "zoom": "2-18",
        "tilt": "0-70",
        "heading": "0-360",
        "duration": "milliseconds"
    },
    "popup": {
        "title_field": "field_name",
        "label_field": "field_name",
        "content_fields": []
    },
    "elevation_info": {
        "mode": "on-the-ground|relative-to-ground",
        "offset": "number"
    },
    "zoom_to_extent": "boolean",
    "reasoning": "technical explanation",
    "insight": "full user-facing narration: data context, patterns, suggested next action"
}
"""

# Schema for camera-only decisions
CAMERA_SCHEMA = """
{
    "center": [longitude, latitude],
    "zoom": "2-18",
    "tilt": "0-70",
    "heading": "0-360",
    "duration": "milliseconds",
    "reasoning": "why these settings"
}
"""

# Schema for spotlight mode (single feature highlight)
SPOTLIGHT_SCHEMA = """
{
    "enabled": true,
    "title": "feature name or title",
    "subtitle": "secondary info",
    "attributes": [
        {"label": "display label", "value": "field value"}
    ],
    "camera": {
        "center": [lon, lat],
        "zoom": "16-18",
        "tilt": "60-70",
        "heading": "0-360"
    },
    "reasoning": "why spotlight this feature"
}
"""



# Schema for SpatialAnalyst decisions
SPATIAL_ANALYST_SCHEMA = """
{
    "chain": [
        {
            "tool": "CreateBuffers|CreateDriveTimeAreas|FindNearest|SummarizeNearby|SummarizeWithin|OverlayLayers|JoinFeatures|DissolveBoundaries|FindHotSpots|FindPointClusters|CalculateDensity|AggregatePoints|EnrichLayer",
            "params": {
                "inputLayer": {"url": "service_url", "filter": "WHERE or null"},
                "distances": [500],
                "units": "Meters|Kilometers|Miles|Minutes|Hours",
                "dissolveType": "None|Dissolve",
                "overlayType": "Intersect|Union|Erase",
                "travelMode": "Driving|Walking|Trucking",
                "analysisField": "field_name or null",
                "shapeType": "FishnetSquare|FishnetHexagon|DataDefined",
                "summaryFields": [{"statisticType": "Sum|Mean|Min|Max|Count", "onStatisticField": "field"}],
                "outputName": {"serviceProperties": {"name": "temp_name"}}
            },
            "result_param": "bufferLayer|driveTimeAreasLayer|nearestLayer|resultLayer|outputLayer|hotSpotsResultLayer|pointClustersResultLayer|aggregatedLayer|enrichedLayer|dissolvedLayer"
        }
    ],
    "reasoning": "explanation of tool selection and parameters",
    "confidence": 0.85,
    "confidence_factors": ["factor1", "factor2"],
    "narration_hint": "human-readable description in Spanish",
    "suggested_next_steps": ["suggestion1", "suggestion2"]
}
"""


# NOTE: The schema strings above are kept as documentation reference only.
# No runtime code uses them — the actual LLM structured output is driven
# by the system prompts in a2a/prompts/*.txt and json_object mode.
