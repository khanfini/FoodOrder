from datetime import timedelta
from unittest.mock import patch

import jdatetime
from django.test import TestCase
from django.urls import reverse

from .models import Campaign, Catering, CustomUser, Department, Location, Member, Order, get_order_settings
from .views import is_locked_day


class WeeklyOrderTests(TestCase):
    def setUp(self):
        location = Location.objects.create(name='دفتر مرکزی')
        self.department = Department.objects.create(name='فناوری', location=location)
        self.user = CustomUser.objects.create_user(
            username='department-user',
            password='test-password',
            department=self.department,
        )
        self.member = Member.objects.create(name='کارمند تست', department=self.department)
        catering = Catering.objects.create(name='کترینگ تست')
        today = jdatetime.date.today()
        self.today = today
        self.campaign = Campaign.objects.create(
            catering=catering,
            week_number=1,
            start_date=(today - timedelta(days=2)).togregorian(),
            end_date=(today + timedelta(days=3)).togregorian(),
        )
        self.menu = {
            today - timedelta(days=2): ('غذای گذشته ۱', 'غذای گذشته ۲'),
            today: ('غذای امروز ۱', 'غذای امروز ۲'),
            today + timedelta(days=1): ('غذای فردا ۱', 'غذای فردا ۲'),
        }
        self.client.force_login(self.user)

    def weekly_patches(self):
        return (
            patch('appfoodorder.views.get_active_campaign', return_value=self.campaign),
            patch('appfoodorder.views.get_next_campaign', return_value=None),
            patch('appfoodorder.views.get_campaign_menu_dict', return_value=self.menu),
            patch('appfoodorder.views.get_member_month_history', return_value=([], {})),
        )

    def test_regular_user_sees_remaining_current_week_days_without_orders(self):
        active, next_campaign, menu, history = self.weekly_patches()
        with active, next_campaign, menu, history:
            response = self.client.get(reverse('weekly_order'), {'member_id': self.member.id})

        self.assertEqual(response.status_code, 200)
        days = response.context['current_week_data']
        self.assertEqual([day['date'] for day in days], [self.today, self.today + timedelta(days=1)])
        self.assertTrue(all(day['existing_choice'] is None for day in days))

    def test_locked_menu_can_be_changed_to_absent(self):
        order = Order.objects.create(
            member=self.member,
            date=self.today.togregorian(),
            choice_food=1,
            menu_locked=True,
        )
        date_str = self.today.strftime('%Y%m%d')
        active, next_campaign, menu, history = self.weekly_patches()
        with active, next_campaign, menu, history:
            response = self.client.get(reverse('weekly_order'), {'member_id': self.member.id})
            html = response.content.decode()
            self.assertIn(f'id="current_m1_{date_str}" value="1"', html)
            self.assertIn(f'id="current_abs_{date_str}" value="0"', html)
            self.assertIn('disabled', html[html.index(f'id="current_m1_{date_str}"'):html.index(f'id="current_m1_{date_str}"') + 200])
            self.assertNotIn('disabled', html[html.index(f'id="current_abs_{date_str}"'):html.index(f'id="current_abs_{date_str}"') + 200])

            response = self.client.post(reverse('weekly_order'), {
                'member_id': self.member.id,
                'edit_current_week': '1',
                f'current_choice_{date_str}': '0',
            })

        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.choice_food, 0)

    def test_locked_menu_cannot_be_changed_to_another_menu(self):
        order = Order.objects.create(
            member=self.member,
            date=self.today.togregorian(),
            choice_food=1,
            menu_locked=True,
        )
        active, next_campaign, menu, history = self.weekly_patches()
        with active, next_campaign, menu, history:
            self.client.post(reverse('weekly_order'), {
                'member_id': self.member.id,
                'edit_current_week': '1',
                f'current_choice_{self.today.strftime("%Y%m%d")}': '2',
            })

        order.refresh_from_db()
        self.assertEqual(order.choice_food, 1)

    def test_absent_unlocked_legacy_order_cannot_change_to_menu(self):
        # مانند داده‌های واقعی: سفارش قدیمی با menu_locked=False و حضور ندارم
        order = Order.objects.create(
            member=self.member, date=self.today.togregorian(), choice_food=0, menu_locked=False,
        )
        active, next_campaign, menu, history = self.weekly_patches()
        with active, next_campaign, menu, history:
            response = self.client.get(reverse('weekly_order'), {'member_id': self.member.id})
            self.assertTrue(response.context['current_week_data'][0]['is_locked'])
            self.client.post(reverse('weekly_order'), {
                'member_id': self.member.id,
                'edit_current_week': '1',
                f'current_choice_{self.today.strftime("%Y%m%d")}': '1',
            })
        order.refresh_from_db()
        self.assertEqual(order.choice_food, 0)

    def test_admin_can_change_registered_menu_only_today(self):
        admin = CustomUser.objects.create_user(username='admin-user', password='x', is_staff=True)
        self.client.force_login(admin)
        past = self.today - timedelta(days=2)
        tomorrow = self.today + timedelta(days=1)
        orders = {
            day: Order.objects.create(member=self.member, date=day.togregorian(), choice_food=1)
            for day in (past, self.today, tomorrow)
        }
        active, next_campaign, menu, history = self.weekly_patches()
        with active, next_campaign, menu, history:
            response = self.client.get(reverse('weekly_order'), {'member_id': self.member.id})
            locks = {day['date']: day['is_locked'] for day in response.context['current_week_data']}
            self.assertEqual(locks, {self.today: False, tomorrow: True})
            self.client.post(reverse('weekly_order'), {
                'member_id': self.member.id,
                'edit_current_week': '1',
                **{f'current_choice_{day:%Y%m%d}': '2' for day in orders},
            })
        for day, order in orders.items():
            with self.subTest(day=day):
                order.refresh_from_db()
                self.assertEqual(order.choice_food, 2 if day == self.today else 1)
        self.assertTrue(orders[self.today].menu_locked)

    def test_admin_cannot_change_registered_menu_in_next_week(self):
        admin = CustomUser.objects.create_superuser(username='next-week-admin', password='x')
        self.client.force_login(admin)
        future = self.today + timedelta(days=7)
        next_campaign = Campaign.objects.create(
            catering=self.campaign.catering, week_number=2,
            start_date=future.togregorian(), end_date=future.togregorian(),
        )
        order = Order.objects.create(member=self.member, date=future.togregorian(), choice_food=1)
        active, _, _, history = self.weekly_patches()
        with active, history, patch('appfoodorder.views.get_next_campaign', return_value=next_campaign), patch(
            'appfoodorder.views.get_campaign_menu_dict',
            side_effect=lambda campaign: self.menu if campaign == self.campaign else {future: ('غذا ۱', 'غذا ۲')},
        ):
            response = self.client.get(reverse('weekly_order'), {'member_id': self.member.id})
            self.assertTrue(response.context['next_week_data'][0]['is_locked'])
            self.client.post(reverse('weekly_order'), {
                'member_id': self.member.id, 'submit_next_week': '1', f'choice_{future:%Y%m%d}': '2',
            })
        order.refresh_from_db()
        self.assertEqual(order.choice_food, 1)

    def test_new_day_can_select_menu_freely(self):
        tomorrow = self.today + timedelta(days=1)
        active, next_campaign, menu, history = self.weekly_patches()
        with active, next_campaign, menu, history:
            self.client.post(reverse('weekly_order'), {
                'member_id': self.member.id,
                'edit_current_week': '1',
                f'current_choice_{tomorrow.strftime("%Y%m%d")}': '2',
            })
        order = Order.objects.get(member=self.member, date=tomorrow.togregorian())
        self.assertEqual(order.choice_food, 2)
        self.assertTrue(order.menu_locked)

    def test_thursday_order_is_locked_like_other_days(self):
        settings_obj = get_order_settings()
        thursday = self.today + timedelta(days=(5 - self.today.weekday()) % 7)
        order = Order(member=self.member, date=thursday.togregorian(), choice_food=1)

        self.assertTrue(is_locked_day(order, thursday, settings_obj))


class DailyOrderFormTests(TestCase):
    def test_absent_choice_uses_order_model_value(self):
        from .views import OrderForm

        choices = dict(OrderForm(user=CustomUser()).fields['choice_food'].choices)
        self.assertIn(0, choices)
        self.assertNotIn(3, choices)

    def test_only_admin_can_change_todays_registered_menu(self):
        department = Department.objects.create(name='فناوری')
        member = Member.objects.create(name='کارمند', department=department)
        user = CustomUser.objects.create_user(username='daily-user', department=department)
        admin = CustomUser.objects.create_superuser(username='daily-admin', password='x')
        today = jdatetime.date.today()
        order = Order.objects.create(member=member, date=today.togregorian(), choice_food=1)
        with patch('appfoodorder.views.load_menu_dict', return_value=({}, [])), patch(
            'appfoodorder.views.get_daily_menu_names', return_value=('غذا ۱', 'غذا ۲'),
        ):
            for actor, choice, expected in ((user, 2, 1), (admin, 2, 2), (user, 0, 0), (user, 1, 0), (admin, 1, 1)):
                with self.subTest(actor=actor.username, choice=choice):
                    self.client.force_login(actor)
                    response = self.client.post(reverse('order'), {'member': member.id, 'choice_food': choice})
                    self.assertRedirects(response, reverse('order'), fetch_redirect_response=False)
                    order.refresh_from_db()
                    self.assertEqual(order.choice_food, expected)


class SurveyDashboardTests(TestCase):
    def setUp(self):
        from .models import Survey

        self.department = Department.objects.create(name='مالی')
        self.member = Member.objects.create(name='کارمند', department=self.department)
        today = jdatetime.date.today()
        self.days = [today - timedelta(days=i) for i in range(3)]
        self.campaigns = []
        for i, name in enumerate(('کترینگ الف', 'کترینگ ب')):
            catering = Catering.objects.create(name=name)
            campaign = Campaign.objects.create(
                catering=catering, week_number=i + 1,
                start_date=self.days[-1].togregorian(), end_date=self.days[0].togregorian(),
            )
            self.campaigns.append(campaign)
        ratings = {0: ['good', 'good', 'average'], 1: ['bad', 'bad', 'average']}
        for idx, campaign in enumerate(self.campaigns):
            for d, rating in zip(self.days, ratings[idx]):
                member = Member.objects.create(name=f'm{idx}{d}', department=self.department)
                Survey.objects.create(member=member, campaign=campaign, date=d.togregorian(),
                                      menu_choice=1, rating=rating)
        self.menu = {d: (f'غذا {d.day}', 'دوم') for d in self.days}
        self.admin = CustomUser.objects.create_user(username='boss', password='x', is_staff=True)
        self.regular = CustomUser.objects.create_user(username='regular', password='x', department=self.department)

    def test_scores_rank_caterings(self):
        from .survey_dashboard import build_dashboard

        with patch('appfoodorder.views.get_campaign_menu_dict', return_value=self.menu):
            ctx = build_dashboard()
        cards = ctx['catering_cards']
        self.assertEqual(cards[0]['name'], 'کترینگ الف')
        self.assertGreater(cards[0]['score'], cards[1]['score'])
        self.assertEqual(ctx['kpi']['votes'], 6)
        self.assertIn('gauges', ctx['charts'])

    def test_admin_only(self):
        with patch('appfoodorder.views.get_campaign_menu_dict', return_value=self.menu):
            self.client.force_login(self.regular)
            self.assertEqual(self.client.get(reverse('survey_dashboard')).status_code, 302)
            self.client.force_login(self.admin)
            response = self.client.get(reverse('survey_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'کترینگ الف')

    def test_empty_dashboard(self):
        from .models import Survey

        Survey.objects.all().delete()
        self.client.force_login(self.admin)
        response = self.client.get(reverse('survey_dashboard'))
        self.assertContains(response, 'هنوز نظری ثبت نشده است')
