"""
داشبورد «در یک نگاه» نظرسنجی غذا برای مدیر.

محاسبه شاخص‌ها با pandas و ساخت نمودارهای تعاملی با Plotly انجام می‌شود.

قرارداد امتیاز:
    خوب = 100، متوسط = 50، ضعیف = 0  →  «شاخص رضایت» بین 0 تا 100
برای اینکه غذا یا کترینگی با تعداد رأی کم رتبه غیرواقعی نگیرد،
از میانگین وزنی بیزی (Bayesian average) استفاده می‌شود.
"""
from datetime import date as date_cls

import jdatetime
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .models import Campaign, Catering, Order, Survey

RATING_SCORE = {'good': 100, 'average': 50, 'bad': 0}
RATING_LABEL = {'good': 'خوب', 'average': 'متوسط', 'bad': 'ضعیف'}
RATING_COLOR = {'good': '#10b981', 'average': '#f59e0b', 'bad': '#ef4444'}
SCORE_COLORSCALE = [[0, '#ef4444'], [0.4, '#f97316'], [0.55, '#f59e0b'], [0.7, '#84cc16'], [1, '#10b981']]
PALETTE = ['#6366f1', '#0ea5e9', '#14b8a6', '#f43f5e', '#a855f7', '#f59e0b', '#22c55e', '#64748b']
FONT = 'Vazir, Vazirmatn, Tahoma, sans-serif'

# حداقل رأی فرضی برای میانگین بیزی
FOOD_PRIOR_VOTES = 5
CATERING_PRIOR_VOTES = 10

PLOTLY_CONFIG = {
    'displaylogo': False,
    'responsive': True,
    'modeBarButtonsToRemove': ['lasso2d', 'select2d', 'autoScale2d'],
    'toImageButtonOptions': {'format': 'png', 'scale': 2},
}


# ─────────────────────────── ابزارهای کمکی ───────────────────────────

def get_grade(score):
    """تبدیل امتیاز 0 تا 100 به رتبه کیفی."""
    if score is None or pd.isna(score):
        return {'letter': '—', 'label': 'بدون داده', 'color': '#94a3b8'}
    if score >= 85:
        return {'letter': 'A', 'label': 'عالی', 'color': '#059669'}
    if score >= 70:
        return {'letter': 'B', 'label': 'خوب', 'color': '#65a30d'}
    if score >= 55:
        return {'letter': 'C', 'label': 'متوسط', 'color': '#d97706'}
    if score >= 40:
        return {'letter': 'D', 'label': 'ضعیف', 'color': '#ea580c'}
    return {'letter': 'E', 'label': 'بحرانی', 'color': '#dc2626'}


def bayesian(mean, count, prior_mean, prior_votes):
    return (mean * count + prior_mean * prior_votes) / (count + prior_votes)


def jalali_str(greg_date):
    return jdatetime.date.fromgregorian(date=greg_date).strftime('%Y/%m/%d')


def base_layout(fig, height=380, **kwargs):
    layout = dict(
        height=height,
        font=dict(family=FONT, size=13, color='#334155'),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        margin=dict(l=20, r=20, t=30, b=30),
        hoverlabel=dict(font=dict(family=FONT, size=13)),
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
    )
    layout.update(kwargs)
    fig.update_layout(**layout)
    fig.update_xaxes(gridcolor='#eef2f7', zerolinecolor='#e2e8f0')
    fig.update_yaxes(gridcolor='#eef2f7', zerolinecolor='#e2e8f0')
    return fig


def to_html(fig):
    return fig.to_html(full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)


# ─────────────────────────── آماده‌سازی داده ───────────────────────────

def _campaign_menus(campaigns):
    """منوی هر کمپین فقط یک‌بار از فایل اکسل خوانده می‌شود."""
    from .views import get_campaign_menu_dict  # جلوگیری از import حلقوی

    menus = {}
    for campaign in campaigns:
        try:
            menus[campaign.id] = get_campaign_menu_dict(campaign)
        except Exception:
            menus[campaign.id] = {}
    return menus


def build_survey_frame(catering_id=None):
    """جدول تخت نظرسنجی‌ها همراه نام غذا، کترینگ و دپارتمان."""
    surveys = Survey.objects.select_related('campaign__catering', 'member__department')
    if catering_id:
        surveys = surveys.filter(campaign__catering_id=catering_id)

    rows = list(surveys.values(
        'date', 'rating', 'menu_choice', 'campaign_id',
        'campaign__week_number', 'campaign__catering_id', 'campaign__catering__name',
        'member__department__name',
    ))
    if not rows:
        return pd.DataFrame()

    campaigns = Campaign.objects.filter(id__in={r['campaign_id'] for r in rows})
    menus = _campaign_menus(campaigns)

    records = []
    for r in rows:
        jd = jdatetime.date.fromgregorian(date=r['date'])
        menu_pair = menus.get(r['campaign_id'], {}).get(jd, ('', ''))
        food = ''
        if r['menu_choice'] in (1, 2):
            food = (menu_pair[r['menu_choice'] - 1] or '').strip()
        if not food:
            food = f"منوی {r['menu_choice']} ({jd.strftime('%m/%d')})"
        records.append({
            'date': r['date'],
            'jdate': jd.strftime('%Y/%m/%d'),
            'weekday': jd.weekday(),
            'rating': r['rating'],
            'score': RATING_SCORE.get(r['rating'], 0),
            'menu_choice': r['menu_choice'],
            'food': food,
            'campaign_id': r['campaign_id'],
            'catering_id': r['campaign__catering_id'],
            'catering': r['campaign__catering__name'],
            'week': r['campaign__week_number'],
            'department': r['member__department__name'] or 'نامشخص',
        })
    return pd.DataFrame.from_records(records)


def served_frame(catering_id=None):
    """
    غذاهای سرو‌شده هر کترینگ تا امروز (هر سفارش منوی ۱/۲ در روزهای منوی کمپین)
    همراه تعداد نظرسنجی همان غذا؛ پایه محاسبه درصد مشارکت هر کترینگ و هر غذا.
    """
    today = jdatetime.date.today()
    campaigns = Campaign.objects.select_related('catering').filter(start_date__lte=date_cls.today())
    if catering_id:
        campaigns = campaigns.filter(catering_id=catering_id)
    campaigns = list(campaigns)
    if not campaigns:
        return pd.DataFrame()
    menus = _campaign_menus(campaigns)

    records = []
    for campaign in campaigns:
        menu = menus.get(campaign.id, {})
        days = [d for d in menu if d <= today]
        if not days:
            continue
        greg = {d.togregorian(): d for d in days}
        orders = (Order.objects.filter(date__in=list(greg), choice_food__in=(1, 2))
                  .values('date', 'choice_food'))
        surveys = (Survey.objects.filter(campaign=campaign, date__in=list(greg))
                   .values('date', 'menu_choice'))
        counter = {}
        for o in orders:
            counter.setdefault((o['date'], o['choice_food']), [0, 0])[0] += 1
        for s in surveys:
            counter.setdefault((s['date'], s['menu_choice']), [0, 0])[1] += 1
        for (gdate, choice), (served, rated) in counter.items():
            jd = greg[gdate]
            pair = menu.get(jd, ('', ''))
            food = (pair[choice - 1] or '').strip() if choice in (1, 2) else ''
            records.append({
                'catering': campaign.catering.name,
                'catering_id': campaign.catering_id,
                'food': food or f"منوی {choice} ({jd.strftime('%m/%d')})",
                'date': gdate,
                'served': served,
                'rated': rated,
            })
    return pd.DataFrame.from_records(records)


def participation_by(served, keys):
    if served.empty:
        return {}
    grouped = served.groupby(keys)[['served', 'rated']].sum()
    result = {}
    for key, row in grouped.iterrows():
        rate = min(row['rated'] / row['served'] * 100, 100) if row['served'] else 0
        result[key] = {'served': int(row['served']), 'rated': int(row['rated']), 'rate': round(float(rate), 1)}
    return result


# ─────────────────────────── شاخص‌ها ───────────────────────────

def _distribution(group):
    counts = group['rating'].value_counts()
    total = len(group)
    return {k: round(counts.get(k, 0) / total * 100, 1) for k in RATING_SCORE}


def food_scores(df):
    overall = df['score'].mean()
    grouped = df.groupby(['food', 'catering'], sort=False)
    result = grouped.agg(votes=('score', 'size'), raw=('score', 'mean')).reset_index()
    dist = grouped.apply(lambda g: pd.Series(_distribution(g)), include_groups=False).reset_index()
    result = result.merge(dist, on=['food', 'catering'])
    result['adjusted'] = bayesian(result['raw'], result['votes'], overall, FOOD_PRIOR_VOTES)
    result['net'] = result['good'] - result['bad']
    return result.sort_values('adjusted', ascending=False).reset_index(drop=True)


def catering_scores(df, foods):
    overall = df['score'].mean()
    rows = []
    for (catering_id, name), group in df.groupby(['catering_id', 'catering'], sort=False):
        dist = _distribution(group)
        raw = group['score'].mean()
        adjusted = bayesian(raw, len(group), overall, CATERING_PRIOR_VOTES)
        daily = group.groupby('date')['score'].mean()
        cat_foods = foods[foods['catering'] == name]
        rows.append({
            'catering_id': catering_id,
            'catering': name,
            'votes': len(group),
            'raw': raw,
            'score': adjusted,
            'good': dist['good'],
            'average': dist['average'],
            'bad': dist['bad'],
            'net': dist['good'] - dist['bad'],
            'menu1': group.loc[group['menu_choice'] == 1, 'score'].mean(),
            'menu2': group.loc[group['menu_choice'] == 2, 'score'].mean(),
            'volatility': daily.std() if len(daily) > 1 else 0,
            'food_count': len(cat_foods),
            'foods': cat_foods,
            'daily': daily,
        })
    rows.sort(key=lambda r: r['score'], reverse=True)
    return rows


# ─────────────────────────── تحلیل متنی ───────────────────────────

def analyse_catering(row, rank, total):
    grade = get_grade(row['score'])
    foods = row['foods']
    reliable = foods[foods['votes'] >= 2]
    pool = reliable if not reliable.empty else foods

    # نقطه قوت فقط غذاهایی که واقعاً رضایت قابل‌قبول دارند؛ و بدون هم‌پوشانی با فهرست ضعیف
    strong_pool = pool[(pool['adjusted'] >= 55) | (pool['good'] > pool['bad'])]
    strengths = strong_pool.head(2)['food'].tolist()
    weak = pool[((pool['bad'] >= 40) | (pool['adjusted'] < 40)) & ~pool['food'].isin(strengths)]
    weak = weak.sort_values('adjusted').head(3)['food'].tolist()
    if not strengths and not pool.empty:
        points_extra = f"هیچ غذایی به سطح رضایت قابل‌قبول نرسیده؛ بهترین عملکرد مربوط به «{pool.iloc[0]['food']}» است."
    else:
        points_extra = None

    points = []
    points.append(
        f"رتبه {rank} از {total} با شاخص رضایت {row['score']:.0f} از ۱۰۰ "
        f"(سطح «{grade['label']}») بر پایه {row['votes']} رأی."
    )
    points.append(
        f"{row['good']:.0f}٪ آرا «خوب»، {row['average']:.0f}٪ «متوسط» و {row['bad']:.0f}٪ «ضعیف» بوده؛ "
        f"رضایت خالص (خوب منهای ضعیف) {row['net']:+.0f} واحد است."
    )
    if strengths:
        points.append('نقطه قوت: ' + '، '.join(f'«{f}»' for f in strengths) + ' بیشترین رضایت را داشته‌اند.')
    elif points_extra:
        points.append(points_extra)
    if weak:
        points.append('نیازمند بازنگری: ' + '، '.join(f'«{f}»' for f in weak) + ' سهم بالایی از رأی ضعیف دارند.')

    if not pd.isna(row['menu1']) and not pd.isna(row['menu2']):
        gap = row['menu1'] - row['menu2']
        if abs(gap) >= 10:
            better = 'منوی ۱' if gap > 0 else 'منوی ۲'
            points.append(f'{better} به‌طور محسوس ({abs(gap):.0f} واحد) بهتر از منوی دیگر ارزیابی شده است.')
        else:
            points.append('کیفیت منوی ۱ و منوی ۲ هم‌تراز ارزیابی شده است.')

    if row['volatility'] >= 20:
        points.append('کیفیت از روزی به روز دیگر نوسان زیادی دارد؛ ثبات طبخ نیاز به پیگیری دارد.')
    elif row['volatility'] >= 10:
        points.append('کیفیت روزانه نسبتاً پایدار است، اما نوسان قابل‌توجهی در برخی روزها دیده می‌شود.')
    else:
        points.append('کیفیت ارائه در روزهای مختلف پایدار بوده است.')

    recommendations = {
        'A': 'ادامه همکاری با اولویت بالا توصیه می‌شود.',
        'B': 'همکاری قابل ادامه است؛ با بهبود غذاهای ضعیف می‌تواند به سطح عالی برسد.',
        'C': 'ادامه همکاری مشروط به اصلاح غذاهای کم‌امتیاز و پایش هفتگی توصیه می‌شود.',
        'D': 'جلسه بازخورد با کترینگ و تعیین مهلت اصلاح کیفیت ضروری است.',
        'E': 'وضعیت بحرانی است؛ بازنگری جدی یا جایگزینی کترینگ پیشنهاد می‌شود.',
    }
    return {
        'grade': grade,
        'points': points,
        'recommendation': recommendations.get(grade['letter'], ''),
    }


def overall_insights(df, caterings, foods, participation):
    insights = []
    if len(caterings) > 1:
        best, worst = caterings[0], caterings[-1]
        insights.append(
            f"بهترین کترینگ «{best['catering']}» با امتیاز {best['score']:.0f} و ضعیف‌ترین "
            f"«{worst['catering']}» با امتیاز {worst['score']:.0f}؛ اختلاف {best['score'] - worst['score']:.0f} واحد."
        )
    reliable = foods[foods['votes'] >= 2]
    pool = reliable if not reliable.empty else foods
    if not pool.empty:
        top = pool.iloc[0]
        bottom = pool.iloc[-1]
        insights.append(f"محبوب‌ترین غذا «{top['food']}» ({top['catering']}) با امتیاز {top['adjusted']:.0f}.")
        if len(pool) > 1:
            insights.append(f"کم‌امتیازترین غذا «{bottom['food']}» ({bottom['catering']}) با امتیاز {bottom['adjusted']:.0f}.")
    critical = int(((pool['bad'] >= 50) & (pool['votes'] >= 2)).sum()) if not pool.empty else 0
    if critical:
        insights.append(f"{critical} غذا بیش از نیمی از آرا را «ضعیف» گرفته‌اند و باید از چرخه منو حذف یا اصلاح شوند.")
    if participation['eligible']:
        level = 'مطلوب' if participation['rate'] >= 60 else 'متوسط' if participation['rate'] >= 30 else 'پایین'
        insights.append(
            f"نرخ مشارکت در نظرسنجی {participation['rate']:.0f}٪ ({level}) است؛ "
            f"{participation['surveys']} نظر از {participation['eligible']} غذای سرو‌شده."
        )
    return insights


# ─────────────────────────── نمودارها ───────────────────────────

def chart_catering_gauges(caterings):
    count = len(caterings)
    cols = min(count, 4)
    rows = (count + cols - 1) // cols
    fig = make_subplots(
        rows=rows, cols=cols,
        specs=[[{'type': 'indicator'}] * cols for _ in range(rows)],
        vertical_spacing=0.25,
    )
    for i, row in enumerate(caterings):
        grade = get_grade(row['score'])
        fig.add_trace(go.Indicator(
            mode='gauge+number',
            value=round(row['score'], 1),
            number={'suffix': '', 'font': {'size': 34, 'color': grade['color']}},
            title={'text': f"<b>{row['catering']}</b><br><span style='font-size:12px;color:{grade['color']}'>"
                           f"{grade['letter']} · {grade['label']} · {row['votes']} رأی</span>",
                   'font': {'size': 15}},
            gauge={
                'axis': {'range': [0, 100], 'tickwidth': 1, 'tickcolor': '#cbd5e1'},
                'bar': {'color': grade['color'], 'thickness': 0.3},
                'bgcolor': 'white',
                'borderwidth': 0,
                'steps': [
                    {'range': [0, 40], 'color': '#fee2e2'},
                    {'range': [40, 55], 'color': '#ffedd5'},
                    {'range': [55, 70], 'color': '#fef3c7'},
                    {'range': [70, 85], 'color': '#ecfccb'},
                    {'range': [85, 100], 'color': '#d1fae5'},
                ],
            },
        ), row=i // cols + 1, col=i % cols + 1)
    base_layout(fig, height=260 * rows, margin=dict(l=30, r=30, t=70, b=10))
    return to_html(fig)


def chart_catering_distribution(caterings):
    names = [r['catering'] for r in caterings][::-1]
    fig = go.Figure()
    for key in ('good', 'average', 'bad'):
        values = [r[key] for r in caterings][::-1]
        fig.add_trace(go.Bar(
            y=names, x=values, orientation='h', name=RATING_LABEL[key],
            marker=dict(color=RATING_COLOR[key]),
            text=[f'{v:.0f}٪' if v >= 6 else '' for v in values], textposition='inside',
            hovertemplate='%{y}<br>' + RATING_LABEL[key] + ': %{x:.1f}٪<extra></extra>',
        ))
    base_layout(fig, height=max(240, 60 * len(names) + 90), barmode='stack')
    fig.update_xaxes(range=[0, 100], ticksuffix='٪')
    return to_html(fig)


def chart_food_ranking(foods):
    data = foods.sort_values('adjusted')
    fig = go.Figure(go.Bar(
        y=data['food'] + '  ·  ' + data['catering'],
        x=data['adjusted'],
        orientation='h',
        marker=dict(color=data['adjusted'], colorscale=SCORE_COLORSCALE, cmin=0, cmax=100,
                    line=dict(width=0), colorbar=dict(title='امتیاز', thickness=12)),
        text=[f'{s:.0f}  ({v} رأی)' for s, v in zip(data['adjusted'], data['votes'])],
        textposition='outside',
        customdata=data[['good', 'average', 'bad', 'raw']].values,
        hovertemplate=('<b>%{y}</b><br>امتیاز تعدیل‌شده: %{x:.1f}<br>امتیاز خام: %{customdata[3]:.1f}'
                       '<br>خوب %{customdata[0]:.0f}٪ · متوسط %{customdata[1]:.0f}٪ · ضعیف %{customdata[2]:.0f}٪'
                       '<extra></extra>'),
    ))
    base_layout(fig, height=max(320, 30 * len(data) + 80), margin=dict(l=20, r=20, t=20, b=30))
    fig.update_xaxes(range=[0, 115])
    return to_html(fig)


def chart_food_matrix(foods, caterings):
    """ماتریس محبوبیت × کیفیت: محور افقی تعداد رأی، محور عمودی امتیاز."""
    fig = go.Figure()
    color_map = {r['catering']: PALETTE[i % len(PALETTE)] for i, r in enumerate(caterings)}
    max_votes = max(foods['votes'].max(), 1)
    for name, group in foods.groupby('catering', sort=False):
        fig.add_trace(go.Scatter(
            x=group['votes'], y=group['adjusted'], mode='markers', name=name,
            marker=dict(size=group['votes'] / max_votes * 38 + 10, color=color_map.get(name),
                        opacity=0.78, line=dict(width=1.5, color='white')),
            text=group['food'],
            customdata=group[['good', 'bad']].values,
            hovertemplate=('<b>%{text}</b><br>' + name + '<br>تعداد رأی: %{x}<br>امتیاز: %{y:.1f}'
                           '<br>خوب %{customdata[0]:.0f}٪ · ضعیف %{customdata[1]:.0f}٪<extra></extra>'),
        ))
    median_votes = foods['votes'].median()
    fig.add_hline(y=70, line_dash='dot', line_color='#10b981', annotation_text='مرز کیفیت خوب',
                  annotation_position='top left')
    fig.add_hline(y=40, line_dash='dot', line_color='#ef4444', annotation_text='مرز کیفیت ضعیف',
                  annotation_position='bottom left')
    fig.add_vline(x=median_votes, line_dash='dot', line_color='#94a3b8')
    base_layout(fig, height=430)
    fig.update_xaxes(title='تعداد رأی (میزان سفارش و مشارکت)')
    fig.update_yaxes(title='امتیاز رضایت', range=[-5, 105])
    return to_html(fig)


def chart_daily_trend(df):
    fig = make_subplots(specs=[[{'secondary_y': True}]])
    daily_total = df.groupby('date').agg(score=('score', 'mean'), votes=('score', 'size')).reset_index()
    daily_total['label'] = daily_total['date'].map(jalali_str)
    fig.add_trace(go.Bar(
        x=daily_total['label'], y=daily_total['votes'], name='تعداد رأی',
        marker=dict(color='rgba(148,163,184,0.28)'), hovertemplate='%{x}<br>%{y} رأی<extra></extra>',
    ), secondary_y=True)
    for i, (name, group) in enumerate(df.groupby('catering', sort=False)):
        daily = group.groupby('date')['score'].mean().reset_index()
        daily['label'] = daily['date'].map(jalali_str)
        fig.add_trace(go.Scatter(
            x=daily['label'], y=daily['score'], name=name, mode='lines+markers',
            line=dict(width=3, shape='spline', color=PALETTE[i % len(PALETTE)]),
            marker=dict(size=8),
            hovertemplate='%{x}<br>' + name + ': %{y:.1f}<extra></extra>',
        ), secondary_y=False)
    base_layout(fig, height=380)
    fig.update_xaxes(type='category', categoryorder='category ascending')
    fig.update_yaxes(title='امتیاز رضایت', range=[0, 105], secondary_y=False)
    fig.update_yaxes(title='تعداد رأی', showgrid=False, secondary_y=True)
    return to_html(fig)


def chart_rating_donut(df):
    counts = df['rating'].value_counts()
    keys = [k for k in ('good', 'average', 'bad') if counts.get(k, 0)]
    fig = go.Figure(go.Pie(
        labels=[RATING_LABEL[k] for k in keys], values=[int(counts[k]) for k in keys],
        hole=0.62, sort=False, direction='clockwise',
        marker=dict(colors=[RATING_COLOR[k] for k in keys], line=dict(color='white', width=3)),
        textinfo='percent', hovertemplate='%{label}: %{value} رأی (%{percent})<extra></extra>',
    ))
    fig.add_annotation(text=f"<b>{len(df)}</b><br>رأی", showarrow=False, font=dict(size=20))
    base_layout(fig, height=320, showlegend=True)
    return to_html(fig)


def chart_menu_compare(caterings):
    names = [r['catering'] for r in caterings]
    fig = go.Figure()
    for key, label, color in (('menu1', 'منوی ۱', '#22c55e'), ('menu2', 'منوی ۲', '#3b82f6')):
        values = [None if pd.isna(r[key]) else round(r[key], 1) for r in caterings]
        fig.add_trace(go.Bar(
            x=names, y=values, name=label, marker=dict(color=color),
            text=[f'{v:.0f}' if v is not None else '' for v in values], textposition='outside',
            hovertemplate='%{x}<br>' + label + ': %{y:.1f}<extra></extra>',
        ))
    base_layout(fig, height=320, barmode='group', bargap=0.3)
    fig.update_yaxes(range=[0, 115], title='امتیاز')
    return to_html(fig)


def chart_department_heatmap(df):
    pivot = df.pivot_table(index='department', columns='catering', values='score', aggfunc='mean')
    counts = df.pivot_table(index='department', columns='catering', values='score', aggfunc='size')
    if pivot.empty:
        return ''
    text = [[('' if pd.isna(v) else f'{v:.0f}<br><span style="font-size:10px">{int(counts.iloc[i, j])} رأی</span>')
             for j, v in enumerate(row)] for i, row in enumerate(pivot.values)]
    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=list(pivot.columns), y=list(pivot.index),
        colorscale=SCORE_COLORSCALE, zmin=0, zmax=100, text=text, texttemplate='%{text}',
        hovertemplate='%{y} / %{x}<br>امتیاز: %{z:.1f}<extra></extra>', xgap=3, ygap=3,
        colorbar=dict(title='امتیاز', thickness=12),
    ))
    base_layout(fig, height=max(260, 46 * len(pivot.index) + 100))
    return to_html(fig)


def chart_weekday(df):
    names = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه']
    data = df.groupby('weekday').agg(score=('score', 'mean'), votes=('score', 'size')).reset_index()
    fig = go.Figure(go.Bar(
        x=[names[w] for w in data['weekday']], y=data['score'],
        marker=dict(color=data['score'], colorscale=SCORE_COLORSCALE, cmin=0, cmax=100),
        text=[f'{s:.0f}' for s in data['score']], textposition='outside',
        customdata=data['votes'], hovertemplate='%{x}<br>امتیاز: %{y:.1f}<br>%{customdata} رأی<extra></extra>',
    ))
    base_layout(fig, height=300)
    fig.update_yaxes(range=[0, 115])
    return to_html(fig)


# ─────────────────────────── مسابقه و داستان ───────────────────────────

TEAM_COLORS = ['#6366f1', '#f43f5e', '#0ea5e9', '#f59e0b', '#14b8a6', '#a855f7', '#22c55e', '#64748b']
TEAM_ICONS = ['🏎️', '🚀', '🏍️', '🚲', '🛵', '🚙', '🚤', '🛴']
LOW_DATA_VOTES = 30


def build_race(df, team_colors):
    """
    بازپخش روزبه‌روز مسابقه: امتیاز تجمعی (تعدیل‌شده) هر کترینگ پس از هر روز
    و گزارش گزارشگر برای لحظه‌های مهم (ورود، سبقت، پایان).
    """
    dates = sorted(df['date'].unique())
    names = list(team_colors)
    frames = []
    leader = None
    lead_changes = 0
    entered = set()
    for day in dates:
        upto = df[df['date'] <= day]
        overall = upto['score'].mean()
        scores = {}
        votes = {}
        for name in names:
            group = upto[upto['catering'] == name]
            if group.empty:
                scores[name] = None
                votes[name] = 0
                continue
            scores[name] = round(float(bayesian(group['score'].mean(), len(group), overall, CATERING_PRIOR_VOTES)), 1)
            votes[name] = int(len(group))

        events = []
        for name in names:
            if scores[name] is not None and name not in entered:
                entered.add(name)
                events.append(f'🚦 «{name}» وارد پیست شد!')
        active = {n: s for n, s in scores.items() if s is not None}
        new_leader = max(active, key=active.get) if active else None
        if leader and new_leader and new_leader != leader:
            lead_changes += 1
            events.append(f'🔥 سبقت! «{new_leader}» از «{leader}» جلو زد و صدرنشین شد.')
        elif new_leader and leader is None:
            events.append(f'🏁 «{new_leader}» اولین صدرنشین مسابقه است.')
        leader = new_leader

        day_rows = df[df['date'] == day]
        frames.append({
            'label': jalali_str(day),
            'scores': scores,
            'votes': votes,
            'day_votes': int(len(day_rows)),
            'day_score': round(float(day_rows['score'].mean()), 1),
            'leader': leader,
            'events': events,
        })
    if frames and leader:
        frames[-1]['events'].append(f'🏆 پایان مسابقه تا امروز؛ «{leader}» در صدر است.')
    return {'frames': frames, 'teams': [{'name': n, 'color': c} for n, c in team_colors.items()]}, lead_changes


def build_story(df, teams, foods_pool, participation, lead_changes):
    first, last = jalali_str(df['date'].min()), jalali_str(df['date'].max())
    chapters = [{
        'icon': '🚦',
        'title': 'آغاز رقابت',
        'text': f"از {first} تا {last}، {len(teams)} کترینگ برای جلب رضایت همکاران رقابت کردند. "
                f"همکاران {len(df)} بار به غذاها رأی دادند و {len(foods_pool)} غذا داوری شد.",
    }]
    if len(teams) > 1:
        champ, runner = teams[0], teams[1]
        margin = champ['score'] - runner['score']
        tight = 'نفس‌گیر و تنگاتنگ' if margin < 5 else 'با فاصله‌ای قابل‌توجه' if margin < 15 else 'با برتری قاطع'
        lead_text = (f"در طول مسیر {lead_changes} بار صدر جدول دست‌به‌دست شد. " if lead_changes
                     else 'صدرنشین از ابتدا تا امروز جایگاهش را حفظ کرد. ')
        chapters.append({
            'icon': '⚔️',
            'title': 'نبرد برای صدر',
            'text': lead_text + f"رقابت «{champ['name']}» و «{runner['name']}» {tight} بود؛ اختلاف {margin:.1f} امتیاز.",
        })
    if not foods_pool.empty:
        star = foods_pool.iloc[0]
        chapters.append({
            'icon': '🌟',
            'title': 'ستاره مسابقه',
            'text': f"«{star['food']}» از «{star['catering']}» با امتیاز {star['adjusted']:.0f} و "
                    f"{star['good']:.0f}٪ رأی «خوب»، محبوب‌ترین غذای رقابت شد.",
        })
        if len(foods_pool) > 1:
            flop = foods_pool.iloc[-1]
            chapters.append({
                'icon': '🧯',
                'title': 'لحظه دردسرساز',
                'text': f"«{flop['food']}» از «{flop['catering']}» با {flop['bad']:.0f}٪ رأی «ضعیف» "
                        f"کمترین امتیاز ({flop['adjusted']:.0f}) را گرفت و باید بازنگری شود.",
            })
    engaged = max(teams, key=lambda t: t['participation']['rate'])
    if engaged['participation']['served']:
        chapters.append({
            'icon': '📣',
            'title': 'صدای تماشاگران',
            'text': f"در مجموع {participation['rate']:.0f}٪ از غذاهای سرو‌شده نظرسنجی گرفتند. "
                    f"«{engaged['name']}» با {engaged['participation']['rate']:.0f}٪ مشارکت، بیشترین توجه همکاران را جلب کرد.",
        })
    champ = teams[0]
    verdict = champ['recommendation']
    low = [t['name'] for t in teams if t['low_data']]
    chapters.append({
        'icon': '🏆',
        'title': 'حکم داور',
        'text': f"قهرمان تا امروز «{champ['name']}» با امتیاز {champ['score']:.1f} (سطح {champ['grade']['label']}) است. {verdict}"
                + (f" توجه: داده‌های {'، '.join(low)} هنوز کم است و رتبه ممکن است تغییر کند." if low else ''),
    })
    return chapters


def build_awards(teams, foods_pool):
    awards = []
    champ = teams[0]
    awards.append({'icon': '🏆', 'title': 'قهرمان امتیاز', 'winner': champ['name'],
                   'detail': f"{champ['score']:.1f} از ۱۰۰", 'color': champ['color']})
    engaged = max(teams, key=lambda t: t['participation']['rate'])
    awards.append({'icon': '📣', 'title': 'محبوب تماشاگران', 'winner': engaged['name'],
                   'detail': f"{engaged['participation']['rate']:.0f}٪ مشارکت", 'color': engaged['color']})
    if not foods_pool.empty:
        star = foods_pool.iloc[0]
        color = next((t['color'] for t in teams if t['name'] == star['catering']), '#f59e0b')
        awards.append({'icon': '🌟', 'title': 'بهترین غذا', 'winner': star['food'],
                       'detail': f"{star['catering']} · {star['adjusted']:.0f} امتیاز", 'color': color})
    happy = max(teams, key=lambda t: t['good'])
    awards.append({'icon': '😋', 'title': 'بیشترین رأی خوب', 'winner': happy['name'],
                   'detail': f"{happy['good']:.0f}٪ آرا «خوب»", 'color': happy['color']})
    stable = [t for t in teams if t['days'] >= 2]
    if stable:
        steady = min(stable, key=lambda t: t['volatility'])
        awards.append({'icon': '🎯', 'title': 'پایدارترین کیفیت', 'winner': steady['name'],
                       'detail': f"نوسان روزانه {steady['volatility']:.0f}", 'color': steady['color']})
    return awards


# ─────────────────────────── خروجی نهایی ───────────────────────────

def build_dashboard(catering_id=None):
    df = build_survey_frame(catering_id)
    served = served_frame(catering_id)
    total_served = int(served['served'].sum()) if not served.empty else 0
    total_rated = int(served['rated'].sum()) if not served.empty else 0
    participation = {
        'eligible': total_served,
        'surveys': total_rated,
        'rate': round(min(total_rated / total_served * 100, 100), 1) if total_served else 0,
    }
    context = {
        'has_data': not df.empty,
        'participation': participation,
        'caterings_filter': Catering.objects.filter(campaigns__surveys__isnull=False).distinct().order_by('name'),
        'selected_catering': catering_id,
    }
    if df.empty:
        return context

    foods = food_scores(df)
    caterings = catering_scores(df, foods)
    overall_score = df['score'].mean()

    catering_cards = []
    for rank, row in enumerate(caterings, start=1):
        analysis = analyse_catering(row, rank, len(caterings))
        catering_cards.append({
            'rank': rank,
            'name': row['catering'],
            'score': round(float(row['score']), 1),
            'raw': round(float(row['raw']), 1),
            'votes': row['votes'],
            'good': row['good'], 'average': row['average'], 'bad': row['bad'],
            'food_count': row['food_count'],
            **analysis,
        })

    reliable = foods[foods['votes'] >= 2]
    pool = reliable if not reliable.empty else foods
    top_foods = pool.head(5).to_dict('records')
    bottom_foods = pool.tail(5).iloc[::-1].to_dict('records') if len(pool) > 5 else []

    # ─── تیم‌های مسابقه ───
    cat_part = participation_by(served, 'catering')
    food_part = participation_by(served, ['catering', 'food'])
    team_colors = {row['catering']: TEAM_COLORS[i % len(TEAM_COLORS)] for i, row in enumerate(caterings)}
    teams = []
    for rank, (row, card) in enumerate(zip(caterings, catering_cards), start=1):
        name = row['catering']
        cat_foods = row['foods']
        reliable_foods = cat_foods[cat_foods['votes'] >= 2]
        fpool = reliable_foods if not reliable_foods.empty else cat_foods
        menu = []
        for f in cat_foods.to_dict('records'):
            part = food_part.get((name, f['food']), {'served': 0, 'rated': f['votes'], 'rate': 0})
            menu.append({
                'food': f['food'], 'score': round(float(f['adjusted']), 1), 'votes': int(f['votes']),
                'good': f['good'], 'average': f['average'], 'bad': f['bad'],
                'grade': get_grade(f['adjusted']), **{'served': part['served'], 'rate': part['rate']},
            })
        teams.append({
            'rank': rank,
            'name': name,
            'color': team_colors[name],
            'icon': TEAM_ICONS[(rank - 1) % len(TEAM_ICONS)],
            'score': card['score'],
            'grade': card['grade'],
            'recommendation': card['recommendation'],
            'points': card['points'],
            'votes': row['votes'],
            'good': row['good'], 'average': row['average'], 'bad': row['bad'],
            'volatility': float(row['volatility'] or 0),
            'days': int(len(row['daily'])),
            'participation': cat_part.get(name, {'served': 0, 'rated': row['votes'], 'rate': 0}),
            'best_food': fpool.iloc[0]['food'] if not fpool.empty else '—',
            'best_score': round(float(fpool.iloc[0]['adjusted']), 0) if not fpool.empty else 0,
            'worst_food': fpool.iloc[-1]['food'] if len(fpool) > 1 else None,
            'worst_score': round(float(fpool.iloc[-1]['adjusted']), 0) if len(fpool) > 1 else 0,
            'low_data': row['votes'] < LOW_DATA_VOTES,
            'menu': menu,
        })
    leader_gap = round(teams[0]['score'] - teams[1]['score'], 1) if len(teams) > 1 else None

    race, lead_changes = build_race(df, team_colors)
    podium = [None, None, None]
    for t in teams[:3]:
        podium[t['rank'] - 1] = t
    # چیدمان سکو: نفر دوم، قهرمان، نفر سوم
    podium_order = [p for p in (podium[1], podium[0], podium[2]) if p]

    all_foods = []
    for t in teams:
        for m in t['menu']:
            all_foods.append({**m, 'catering': t['name'], 'color': t['color']})
    all_foods.sort(key=lambda f: f['score'], reverse=True)

    context.update({
        'teams': teams,
        'podium': podium_order,
        'leader_gap': leader_gap,
        'race_json': race,
        'story': build_story(df, teams, pool, participation, lead_changes),
        'awards': build_awards(teams, pool),
        'all_foods': all_foods,
        'max_food_score': max((f['score'] for f in all_foods), default=100),
    })

    context.update({
        'kpi': {
            'votes': len(df),
            'overall': round(float(overall_score), 1),
            'overall_grade': get_grade(overall_score),
            'good_pct': round(float((df['rating'] == 'good').mean()) * 100, 1),
            'bad_pct': round(float((df['rating'] == 'bad').mean()) * 100, 1),
            'foods': len(foods),
            'caterings': len(caterings),
            'best_catering': caterings[0]['catering'],
            'best_food': pool.iloc[0]['food'] if not pool.empty else '—',
        },
        'insights': overall_insights(df, caterings, foods, participation),
        'catering_cards': catering_cards,
        'top_foods': top_foods,
        'bottom_foods': bottom_foods,
        'charts': {
            'gauges': chart_catering_gauges(caterings),
            'distribution': chart_catering_distribution(caterings),
            'food_ranking': chart_food_ranking(foods),
            'food_matrix': chart_food_matrix(foods, caterings),
            'trend': chart_daily_trend(df),
            'donut': chart_rating_donut(df),
            'menu_compare': chart_menu_compare(caterings),
            'department': chart_department_heatmap(df),
            'weekday': chart_weekday(df),
        },
    })
    return context
