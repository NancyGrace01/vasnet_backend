from rest_framework.test import APITestCase
from django.urls import reverse
from core.models import Game

class GameAPITest(APITestCase):
    def setUp(self):
        self.game = Game.objects.create(name="Naija IQ", domain="https://naijaiq.com.ng")

    def test_game_list(self):
        url = reverse('game-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(len(response.json()), 1)
