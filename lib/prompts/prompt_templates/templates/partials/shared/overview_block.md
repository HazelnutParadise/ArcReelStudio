---
protected: true
---
<overview>
{{ project_overview.synopsis or "" }}

题材：{{ project_overview.genre or "" }}
主题：{{ project_overview.theme or "" }}
世界观：{{ project_overview.world_setting or "" }}
{% if project_overview.time_setting %}故事时间：{{ project_overview.time_setting }}
{% endif %}</overview>