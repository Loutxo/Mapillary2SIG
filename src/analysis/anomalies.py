"""
Règles V1 (à enrichir) pour générer des couches d'anomalies depuis mly_objects.

Idées rapides:
- Signalisation: comparer présence récente vs historique (< 24 mois) par proximité d'un point "traffic_sign".
- Voirie: si classes 'pothole'/'road_damage' dispo, lever un flag sur le point + agrégat spatial pour sévérité.
- Propreté: classes 'litter'/'garbage_bag'/'dump' → flags et heatmap.
- Verts: 'vegetation_overgrowth' proche trottoir → flag.
- Mobilier: disparition d'un objet auparavant présent → flag "à vérifier".
"""
